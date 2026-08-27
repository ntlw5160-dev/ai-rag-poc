from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from sqlalchemy import text


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import engine  # noqa: E402
from app.services.procurement_it_classification import (  # noqa: E402
    IT_CATEGORY_ORDER,
    IT_CLASSIFICATION_VERSION,
    classify_it_text,
)
from app.services.procurement_transform_service import ProcurementTransformService  # noqa: E402


TABLES = {
    "bid_notices": "bid_key",
    "contracts": "contract_key",
    "order_plans": "order_plan_key",
    "prespecs": "prespec_key",
}


def classify_table(table: str, key_column: str, *, batch_size: int, force: bool) -> tuple[int, int]:
    processed = 0
    it_count = 0
    last_key = ""
    while True:
        condition = "" if force else "AND COALESCE(it_classification_version, '') <> :version"
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"""
                    SELECT {key_column} AS item_key, search_text, technologies,
                           category_code, category_name, raw_item
                    FROM procurement_graph.{table}
                    WHERE {key_column} > :last_key
                      {condition}
                    ORDER BY {key_column}
                    LIMIT :batch_size
                    """
                ),
                {
                    "last_key": last_key,
                    "batch_size": batch_size,
                    "version": IT_CLASSIFICATION_VERSION,
                },
            ).mappings().all()
        if not rows:
            break

        updates: list[dict[str, object]] = []
        for row in rows:
            result = classify_it_text(
                row.get("search_text"),
                row.get("technologies") or [],
                product_codes=[row.get("category_code")],
                product_names=[row.get("category_name")],
                raw_item=row.get("raw_item"),
            )
            updates.append(
                {
                    "item_key": row["item_key"],
                    "is_it": result.is_it,
                    "it_category": result.it_category,
                    "it_categories": result.it_categories,
                    "classification_basis": result.classification_basis,
                    "version": result.version,
                }
            )
            it_count += int(result.is_it)
        with engine.begin() as connection:
            connection.execute(
                text(
                    f"""
                    UPDATE procurement_graph.{table}
                    SET is_it=:is_it,
                        it_category=:it_category,
                        it_categories=CAST(:it_categories AS JSONB),
                        classification_basis=CAST(:classification_basis AS JSONB),
                        it_classification_version=:version,
                        updated_at=NOW()
                    WHERE {key_column}=:item_key
                    """
                ),
                [
                    {
                        **row,
                        "it_categories": json.dumps(row["it_categories"], ensure_ascii=False),
                        "classification_basis": json.dumps(row["classification_basis"], ensure_ascii=False),
                    }
                    for row in updates
                ],
            )
        processed += len(rows)
        last_key = str(rows[-1]["item_key"])
        print(f"{table}: {processed}개 분류 (IT {it_count}개)")
    return processed, it_count


def propagate_linked_classification() -> int:
    """계약·사전규격·발주계획의 IT 근거를 연결된 공고에 합칩니다."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT b.bid_key,
                       b.it_categories AS bid_categories,
                       b.classification_basis AS bid_basis,
                       linked.source_type,
                       linked.it_categories AS linked_categories,
                       linked.classification_basis AS linked_basis
                FROM procurement_graph.bid_notices b
                JOIN (
                    SELECT b2.bid_key, '계약' AS source_type,
                           c.it_categories, c.classification_basis
                    FROM procurement_graph.bid_notices b2
                    JOIN procurement_graph.contracts c
                      ON b2.bid_notice_no = c.bid_notice_no
                      OR b2.bid_notice_no || b2.bid_notice_ord = c.bid_notice_no
                    WHERE c.is_it = TRUE

                    UNION ALL

                    SELECT b2.bid_key, '사전규격' AS source_type,
                           p.it_categories, p.classification_basis
                    FROM procurement_graph.prespecs p
                    CROSS JOIN LATERAL jsonb_array_elements_text(
                        COALESCE(p.bid_notice_numbers, '[]'::jsonb)
                    ) AS notice(number)
                    JOIN procurement_graph.bid_notices b2
                      ON b2.bid_notice_no = notice.number
                      OR b2.bid_notice_no || b2.bid_notice_ord = notice.number
                    WHERE p.is_it = TRUE

                    UNION ALL

                    SELECT b2.bid_key, '발주계획' AS source_type,
                           o.it_categories, o.classification_basis
                    FROM procurement_graph.order_plans o
                    CROSS JOIN LATERAL jsonb_array_elements_text(
                        COALESCE(o.bid_notice_numbers, '[]'::jsonb)
                    ) AS notice(number)
                    JOIN procurement_graph.bid_notices b2
                      ON b2.bid_notice_no = notice.number
                      OR b2.bid_notice_no || b2.bid_notice_ord = notice.number
                    WHERE o.is_it = TRUE
                ) linked ON linked.bid_key = b.bid_key
                ORDER BY b.bid_key
                """
            )
        ).mappings().all()

    merged: dict[str, dict[str, object]] = {}
    for row in rows:
        bid_key = str(row["bid_key"])
        target = merged.setdefault(
            bid_key,
            {
                "categories": list(row.get("bid_categories") or []),
                "basis": list(row.get("bid_basis") or []),
            },
        )
        categories = target["categories"]
        basis = target["basis"]
        assert isinstance(categories, list)
        assert isinstance(basis, list)
        for category in row.get("linked_categories") or []:
            if category not in categories:
                categories.append(category)
        for evidence in row.get("linked_basis") or []:
            qualified = f"{row['source_type']}:{evidence}"
            if qualified not in basis:
                basis.append(qualified)

    updates: list[dict[str, object]] = []
    for bid_key, item in merged.items():
        category_set = set(item["categories"])
        categories = [category for category in IT_CATEGORY_ORDER if category in category_set]
        if not categories:
            continue
        updates.append(
            {
                "bid_key": bid_key,
                "it_category": categories[0],
                "it_categories": json.dumps(categories, ensure_ascii=False),
                "classification_basis": json.dumps(item["basis"], ensure_ascii=False),
                "version": IT_CLASSIFICATION_VERSION,
            }
        )

    if updates:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.bid_notices
                    SET is_it=TRUE,
                        it_category=:it_category,
                        it_categories=CAST(:it_categories AS JSONB),
                        classification_basis=CAST(:classification_basis AS JSONB),
                        it_classification_version=:version,
                        updated_at=NOW()
                    WHERE bid_key=:bid_key
                    """
                ),
                updates,
            )
    return len(updates)


def main() -> int:
    parser = argparse.ArgumentParser(description="기존 공공조달 정규화 데이터를 IT 분야로 재분류합니다.")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    ProcurementTransformService.ensure_storage()
    total = 0
    total_it = 0
    for table, key_column in TABLES.items():
        count, it_count = classify_table(
            table,
            key_column,
            batch_size=max(1, args.batch_size),
            force=args.force,
        )
        total += count
        total_it += it_count
    propagated = propagate_linked_classification()
    print(f"IT 분류 완료: 전체 {total}개, IT {total_it}개")
    print(f"연결 근거 반영: 계약·사전규격·발주계획으로 공고 {propagated}개 보강")
    print("다음 단계: process_procurement_graph.ps1 --it-classification-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
