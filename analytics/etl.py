"""Полная загрузка витрин аналитического хранилища из операционной БД."""
from __future__ import annotations

import json
import os
import traceback
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

def make_engine():
    url = URL.create(
        "postgresql+psycopg2",
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.getenv("DB_NAME"),
    )
    return create_engine(url, pool_pre_ping=True)

def read_df(engine, query):
    return pd.read_sql_query(text(query), engine)

def date_dimension(dates):
    values = pd.to_datetime(pd.Series(dates).dropna()).dt.date.drop_duplicates()
    rows = []
    for d in sorted(values):
        rows.append({
            "date_key": int(d.strftime("%Y%m%d")),
            "full_date": d,
            "year_num": d.year,
            "quarter_num": (d.month - 1) // 3 + 1,
            "month_num": d.month,
            "month_name": d.strftime("%B"),
            "day_num": d.day,
            "weekday_num": d.isoweekday(),
            "weekday_name": d.strftime("%A"),
        })
    return pd.DataFrame(rows)

def key_map(frame, natural, surrogate):
    return frame[[natural, surrogate]].copy()

def merge_key(frame, mapping, left, right, result):
    if frame.empty:
        frame[result] = pd.Series(dtype="Int64")
        return frame
    return frame.merge(mapping, how="left", left_on=left, right_on=right).drop(columns=[right]).rename(columns={surrogate_name(mapping): result})

def surrogate_name(mapping):
    cols = [c for c in mapping.columns if c.endswith("_key")]
    return cols[0]

def load_table(conn, frame, table):
    if not frame.empty:
        frame.to_sql(table, conn, schema="analytics", if_exists="append", index=False, method="multi", chunksize=1000)
    return int(len(frame))

def main():
    engine = make_engine()
    started = datetime.now()
    run_id = None
    counts = {}
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS analytics"))
            result = conn.execute(text("""
                INSERT INTO analytics.etl_runs(started_at, status)
                VALUES (:started, 'running') RETURNING run_id
            """), {"started": started})
            run_id = result.scalar_one()

        # Source extracts. Only SELECT statements are executed against operational tables.
        with engine.connect() as src:
            outlets = read_df(src, "SELECT outlet_id, name AS outlet_name, address, status FROM outlets")
            products = read_df(src, "SELECT product_id, name AS product_name, category, unit, sale_price AS current_sale_price, is_active FROM products")
            users = read_df(src, """
                SELECT u.user_id, u.full_name, r.role_name, u.outlet_id
                FROM users u LEFT JOIN roles r ON r.role_id = u.role_id
            """)
            materials = read_df(src, "SELECT material_id, name AS material_name, unit, min_stock AS minimum_stock FROM raw_materials")
            sales = read_df(src, """
                SELECT si.sale_item_id, s.sale_id, s.sale_date, s.outlet_id, si.product_id,
                       s.user_id, si.quantity, si.price AS unit_price, si.amount AS revenue
                FROM sale_items si JOIN sales s ON s.sale_id = si.sale_id
            """)
            production = read_df(src, """
                SELECT pb.production_batch_id, pb.production_date, po.outlet_id,
                       poi.product_id, pb.quantity AS produced_quantity, pb.quality_status
                FROM production_batches pb
                JOIN production_order_items poi ON poi.item_id = pb.item_id
                JOIN production_orders po ON po.order_id = poi.order_id
            """)
            quality = read_df(src, """
                SELECT qc.check_id, qc.check_date, qc.user_id, qc.result, qc.comments,
                       pb.production_batch_id, po.outlet_id, poi.product_id
                FROM quality_checks qc
                JOIN production_batches pb ON pb.production_batch_id = qc.production_batch_id
                JOIN production_order_items poi ON poi.item_id = pb.item_id
                JOIN production_orders po ON po.order_id = poi.order_id
            """)
            movements = read_df(src, """
                SELECT mm.movement_id, mm.movement_date, mm.user_id, mm.movement_type,
                       mm.quantity, mm.comment, mb.material_id
                FROM material_movements mm
                JOIN material_batches mb ON mb.batch_id = mm.batch_id
            """)
            writeoffs = read_df(src, """
                SELECT write_off_id, write_off_date, outlet_id, product_id, material_batch_id,
                       user_id, quantity, reason
                FROM write_offs
            """)
            material_batches = read_df(src, "SELECT batch_id, material_id FROM material_batches")

        # Prepare all calendar dates used by facts.
        all_dates = []
        for frame, col in [
            (sales, "sale_date"), (production, "production_date"),
            (quality, "check_date"), (movements, "movement_date"),
            (writeoffs, "write_off_date")
        ]:
            if not frame.empty:
                all_dates.extend(pd.to_datetime(frame[col]).dt.date.tolist())
        dates = date_dimension(all_dates)

        # Build dimension dataframes with deterministic natural-key sorting.
        for df, key in [(outlets, "outlet_id"), (products, "product_id"),
                        (users, "user_id"), (materials, "material_id")]:
            if not df.empty:
                df = df.sort_values(key).drop_duplicates(key, keep="last")

        # Full refresh is limited to analytics schema and leaves public/source tables untouched.
        with engine.begin() as conn:
            conn.execute(text("""
                TRUNCATE analytics.fact_sales, analytics.fact_production,
                         analytics.fact_quality, analytics.fact_material_movement,
                         analytics.fact_writeoff, analytics.dim_date,
                         analytics.dim_outlet, analytics.dim_product,
                         analytics.dim_user, analytics.dim_material
                RESTART IDENTITY CASCADE
            """))
            for table, frame in [
                ("dim_date", dates), ("dim_outlet", outlets),
                ("dim_product", products), ("dim_user", users),
                ("dim_material", materials)
            ]:
                counts[table] = load_table(conn, frame, table)

            def mapping(table, natural, surrogate):
                return pd.read_sql_query(
                    text(f"SELECT {natural}, {surrogate} FROM analytics.{table}"), conn
                )

            dm = mapping("dim_date", "full_date", "date_key")
            om = mapping("dim_outlet", "outlet_id", "outlet_key")
            pm = mapping("dim_product", "product_id", "product_key")
            um = mapping("dim_user", "user_id", "user_key")
            mm = mapping("dim_material", "material_id", "material_key")

            def add_map(df, source_col, mp, natural, surrogate, target):
                if df.empty:
                    df[target] = pd.Series(dtype="Int64")
                    return df
                return df.merge(mp, how="left", left_on=source_col, right_on=natural).drop(columns=[natural]).rename(columns={surrogate: target})

            def add_date(df, col):
                if df.empty:
                    df["date_key"] = pd.Series(dtype="Int64")
                    return df
                temp = df.copy()
                temp["_date"] = pd.to_datetime(temp[col]).dt.date
                return add_map(temp, "_date", dm, "full_date", "date_key", "date_key").drop(columns=["_date"])

            # Sales fact: one row per sold product line; revenue is the line amount.
            fs = add_date(sales, "sale_date")
            fs = add_map(fs, "outlet_id", om, "outlet_id", "outlet_key", "outlet_key")
            fs = add_map(fs, "product_id", pm, "product_id", "product_key", "product_key")
            fs = add_map(fs, "user_id", um, "user_id", "user_key", "user_key")
            fs = fs[["sale_item_id","sale_id","date_key","outlet_key","product_key","user_key","quantity","unit_price","revenue"]]
            counts["fact_sales"] = load_table(conn, fs, "fact_sales")

            # Production fact: one row per produced batch.
            fp = add_date(production, "production_date")
            fp = add_map(fp, "outlet_id", om, "outlet_id", "outlet_key", "outlet_key")
            fp = add_map(fp, "product_id", pm, "product_id", "product_key", "product_key")
            fp = fp[["production_batch_id","date_key","outlet_key","product_key","produced_quantity","quality_status"]]
            counts["fact_production"] = load_table(conn, fp, "fact_production")

            # Quality fact: one row per quality check.
            fq = add_date(quality, "check_date")
            fq = add_map(fq, "outlet_id", om, "outlet_id", "outlet_key", "outlet_key")
            fq = add_map(fq, "product_id", pm, "product_id", "product_key", "product_key")
            fq = add_map(fq, "user_id", um, "user_id", "user_key", "user_key")
            fq = fq[["check_id","production_batch_id","date_key","outlet_key","product_key","user_key","result","comments"]]
            counts["fact_quality"] = load_table(conn, fq, "fact_quality")

            # Material movement fact.
            fm = add_date(movements, "movement_date")
            fm = add_map(fm, "material_id", mm, "material_id", "material_key", "material_key")
            fm = add_map(fm, "user_id", um, "user_id", "user_key", "user_key")
            fm = fm[["movement_id","date_key","material_key","user_key","movement_type","quantity","comment"]]
            counts["fact_material_movement"] = load_table(conn, fm, "fact_material_movement")

            # Write-offs can refer either to raw materials or finished products.
            fw = add_date(writeoffs, "write_off_date")
            fw = add_map(fw, "outlet_id", om, "outlet_id", "outlet_key", "outlet_key")
            fw = add_map(fw, "product_id", pm, "product_id", "product_key", "product_key")
            fw = add_map(fw, "user_id", um, "user_id", "user_key", "user_key")
            if not fw.empty:
                batch_to_material = material_batches.set_index("batch_id")["material_id"].to_dict() if not material_batches.empty else {}
                fw["material_id"] = fw["material_batch_id"].map(batch_to_material)
            else:
                fw["material_id"] = pd.Series(dtype="Int64")
            fw = add_map(fw, "material_id", mm, "material_id", "material_key", "material_key")
            fw["writeoff_kind"] = fw.apply(lambda r: "сырьё" if pd.notna(r["material_key"]) else "продукция", axis=1) if not fw.empty else pd.Series(dtype="object")
            fw = fw[["write_off_id","date_key","outlet_key","product_key","material_key","user_key","quantity","reason","writeoff_kind"]]
            counts["fact_writeoff"] = load_table(conn, fw, "fact_writeoff")

            # Basic data-quality checks.
            checks = [
                ("sales_without_lines", int(read_df(conn, """
                    SELECT COUNT(*) AS n FROM sales s
                    LEFT JOIN sale_items si ON si.sale_id=s.sale_id
                    WHERE si.sale_item_id IS NULL
                """).iloc[0,0]) == 0, "Продажи без товарных строк"),
                ("duplicate_sale_item", int(read_df(conn, """
                    SELECT COUNT(*) AS n FROM (
                      SELECT sale_item_id FROM analytics.fact_sales
                      GROUP BY sale_item_id HAVING COUNT(*) > 1
                    ) q
                """).iloc[0,0]) == 0, "Дубли строк продаж в витрине"),
                ("negative_revenue", int(read_df(conn, """
                    SELECT COUNT(*) AS n FROM analytics.fact_sales WHERE revenue < 0
                """).iloc[0,0]) == 0, "Отрицательная выручка"),
                ("orphan_sales_dimensions", int(read_df(conn, """
                    SELECT COUNT(*) AS n FROM analytics.fact_sales
                    WHERE date_key IS NULL OR outlet_key IS NULL OR product_key IS NULL
                """).iloc[0,0]) == 0, "Продажи без обязательных измерений"),
            ]
            for name, passed, description in checks:
                conn.execute(text("""
                    INSERT INTO analytics.dq_results(run_id, check_name, status, details)
                    VALUES (:run_id, :name, :status, :details)
                """), {"run_id": run_id, "name": name,
                       "status": "passed" if passed else "failed",
                       "details": description})
                if not passed:
                    raise RuntimeError(f"Проверка качества данных не пройдена: {description}")

        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE analytics.etl_runs
                SET finished_at=:finished, status='success', rows_loaded=CAST(:counts AS jsonb)
                WHERE run_id=:run_id
            """), {"finished": datetime.now(), "counts": json.dumps(counts), "run_id": run_id})
        print("ETL завершён успешно. Загружено строк:", counts)

    except Exception as exc:
        if run_id is not None:
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE analytics.etl_runs
                    SET finished_at=:finished, status='failed', error_message=:error,
                        rows_loaded=CAST(:counts AS jsonb)
                    WHERE run_id=:run_id
                """), {"finished": datetime.now(), "error": str(exc),
                       "counts": json.dumps(counts), "run_id": run_id})
        raise
    finally:
        engine.dispose()

if __name__ == "__main__":
    main()
