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
                           category_code, category_name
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
                row.get("category_code"),
                row.get("category_name"),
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
    print(f"IT 분류 완료: 전체 {total}개, IT {total_it}개")
    print("다음 단계: process_procurement_graph.ps1 --neo4j-only --skip-embeddings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
