"""Deterministic generator for the dirty 10-table Quick-Commerce Enterprise SQLite DB.

Generates ~57,000+ rows across 10 normalized tables with realistic data quality
challenges: mixed casing, abbreviations ('BLR' / 'Bengaluru' / 'bengaluru'),
NULLs, composite primary keys, junction tables, and business-rule columns
(gross_amount, discount_amount, refund_amount).
"""

from __future__ import annotations

import argparse
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

DDL_STATEMENTS = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS cities (
    city_id INTEGER PRIMARY KEY,
    city_code TEXT NOT NULL UNIQUE,
    city_name TEXT NOT NULL,
    tier TEXT NOT NULL,
    launch_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dark_stores (
    store_id INTEGER PRIMARY KEY,
    store_code TEXT NOT NULL UNIQUE,
    store_name TEXT NOT NULL,
    city TEXT NOT NULL,
    locality TEXT NOT NULL,
    city_id INTEGER NOT NULL REFERENCES cities(city_id),
    is_active INTEGER NOT NULL,
    opened_at TEXT NOT NULL,
    capacity_orders_hr INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT,
    city_id INTEGER NOT NULL REFERENCES cities(city_id),
    membership_tier TEXT,
    signup_date TEXT NOT NULL,
    is_churned INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY,
    category_name TEXT NOT NULL UNIQUE,
    parent_category TEXT NOT NULL,
    margin_pct REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    product_id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    product_name TEXT NOT NULL,
    brand TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories(category_id),
    mrp REAL NOT NULL,
    selling_price REAL NOT NULL,
    is_perishable INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS riders (
    rider_id INTEGER PRIMARY KEY,
    rider_name TEXT NOT NULL,
    city_id INTEGER NOT NULL REFERENCES cities(city_id),
    home_store_id INTEGER NOT NULL REFERENCES dark_stores(store_id),
    vehicle_type TEXT NOT NULL,
    onboarding_date TEXT NOT NULL,
    rating REAL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    store_id INTEGER NOT NULL REFERENCES dark_stores(store_id),
    rider_id INTEGER REFERENCES riders(rider_id),
    order_status TEXT NOT NULL,
    payment_method TEXT,
    gross_amount REAL NOT NULL,
    discount_amount REAL NOT NULL,
    refund_amount REAL NOT NULL,
    delivery_fee REAL NOT NULL,
    surge_fee REAL NOT NULL,
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    promised_minutes INTEGER NOT NULL,
    actual_minutes INTEGER
);

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    item_discount REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_snapshots (
    store_id INTEGER NOT NULL REFERENCES dark_stores(store_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    snapshot_date TEXT NOT NULL,
    stock_qty INTEGER NOT NULL,
    reorder_level INTEGER NOT NULL,
    PRIMARY KEY (store_id, product_id, snapshot_date)
);

CREATE TABLE IF NOT EXISTS rider_payouts (
    payout_id INTEGER PRIMARY KEY,
    rider_id INTEGER NOT NULL REFERENCES riders(rider_id),
    payout_week TEXT NOT NULL,
    base_pay REAL NOT NULL,
    incentive_pay REAL NOT NULL,
    penalty_deduction REAL NOT NULL,
    payout_status TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_created_at ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_orders_store_status ON orders(store_id, order_status);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_order_items_product ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_dark_stores_city_id ON dark_stores(city_id);
CREATE INDEX IF NOT EXISTS idx_dark_stores_city ON dark_stores(city);
CREATE INDEX IF NOT EXISTS idx_customers_city_tier ON customers(city_id, membership_tier);
CREATE INDEX IF NOT EXISTS idx_riders_store ON riders(home_store_id);
CREATE INDEX IF NOT EXISTS idx_payouts_rider_week ON rider_payouts(rider_id, payout_week);
"""


def seed_database(output_path: Path, seed: int = 42) -> dict[str, int]:
    """Create and populate enterprise_quickcommerce.sqlite deterministically."""
    rng = random.Random(seed)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    conn = sqlite3.connect(output_path)
    try:
        conn.executescript(DDL_STATEMENTS)
        cur = conn.cursor()

        # 1. Cities (6)
        cities_data = [
            (1, "BLR", "Bengaluru", "Tier-1", "2022-03-15"),
            (2, "BOM", "Mumbai", "Tier-1", "2022-05-01"),
            (3, "DEL", "New Delhi", "Tier-1", "2022-07-10"),
            (4, "HYD", "Hyderabad", "Tier-1", "2023-01-20"),
            (5, "PNQ", "Pune", "Tier-2", "2023-06-12"),
            (6, "MAA", "Chennai", "Tier-2", "2023-11-05"),
        ]
        cur.executemany("INSERT INTO cities VALUES (?, ?, ?, ?, ?)", cities_data)

        dirty_city_variants = {
            1: ["Bengaluru", "BLR", "bengaluru", "Bangalore"],
            2: ["Mumbai", "BOM", "mumbai"],
            3: ["New Delhi", "DEL", "Delhi"],
            4: ["Hyderabad", "HYD", "hyderabad"],
            5: ["Pune", "PNQ", "pune"],
            6: ["Chennai", "MAA", "chennai"],
        }
        localities_by_city = {
            1: ["Koramangala 4th Blk", "Indiranagar 100ft Rd", "HSR Layout Sec-2", "Whitefield Main", "Jayanagar 4th T Blk", "Bellandur"],
            2: ["Bandra West", "Andheri Lokhandwala", "Powai Hiranandani", "Lower Parel", "Malad West"],
            3: ["Hauz Khas", "Connaught Place", "Saket Block J", "Dwarka Sec-12", "Vasant Kunj"],
            4: ["Hitech City", "Gachibowli", "Jubilee Hills", "Madhapur", "Kondapur"],
            5: ["Kothrud", "Viman Nagar", "Baner High St", "Wakad"],
            6: ["Adyar", "T Nagar", "Velachery", "Anna Nagar"],
        }

        # 2. Dark Stores (30)
        stores_data = []
        store_city_map: dict[int, int] = {}
        store_id = 1
        for city_id, _, _city_name, _, _ in cities_data:
            variants = dirty_city_variants[city_id]
            for idx, loc in enumerate(localities_by_city[city_id]):
                dirty_city = variants[idx % len(variants)] if idx < len(variants) else rng.choice(variants)
                opened = (date(2023, 1, 1) + timedelta(days=rng.randint(0, 700))).isoformat()
                stores_data.append(
                    (
                        store_id,
                        f"DS-{cities_data[city_id - 1][1]}-{store_id:03d}",
                        f"QuickMart {loc.split()[0]} Hub",
                        dirty_city,
                        loc,
                        city_id,
                        1 if rng.random() > 0.08 else 0,
                        opened,
                        rng.randint(80, 240),
                    )
                )
                store_city_map[store_id] = city_id
                store_id += 1
        cur.executemany("INSERT INTO dark_stores VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", stores_data)
        num_stores = len(stores_data)

        # 3. Customers (3,000)
        first_names = ["Aarav", "Vivaan", "Aditya", "Diya", "Ananya", "Ishaan", "Kabir", "Meera", "Rohan", "Sneha", "Vikram", "Priya"]
        last_names = ["Sharma", "Verma", "Nair", "Patel", "Reddy", "Iyer", "Gupta", "Kapoor", "Rao", "Singh", "Menon", "Joshi"]
        tier_variants = ["Gold", "gold", "GOLD", "Silver", "silver", "Free", "free", None]
        tier_weights = [18, 6, 4, 20, 5, 35, 7, 5]
        customers_data = []
        customer_city_map: dict[int, int] = {}
        for cid in range(1, 3001):
            city_id = rng.choices([1, 2, 3, 4, 5, 6], weights=[30, 25, 18, 13, 8, 6])[0]
            fn = rng.choice(first_names)
            ln = rng.choice(last_names)
            tier = rng.choices(tier_variants, weights=tier_weights)[0]
            signup = (date(2023, 1, 1) + timedelta(days=rng.randint(0, 1000))).isoformat()
            phone = f"+91-98{rng.randint(10000000, 99999999)}" if rng.random() > 0.05 else None
            customers_data.append(
                (
                    cid,
                    f"{fn} {ln}",
                    f"{fn.lower()}.{ln.lower()}{cid}@example.in",
                    phone,
                    city_id,
                    tier,
                    signup,
                    1 if rng.random() < 0.14 else 0,
                )
            )
            customer_city_map[cid] = city_id
        cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?)", customers_data)

        # 4. Categories (6)
        categories_data = [
            (1, "Fresh Produce", "Food & Grocery", 24.5),
            (2, "Dairy & Eggs", "Food & Grocery", 16.0),
            (3, "Snacks & Beverages", "Food & Grocery", 28.0),
            (4, "Instant Food", "Food & Grocery", 22.0),
            (5, "Personal Care", "Lifestyle & Health", 34.0),
            (6, "Household Essentials", "Home & Cleaning", 26.5),
        ]
        cur.executemany("INSERT INTO categories VALUES (?, ?, ?, ?)", categories_data)

        # 5. Products (120)
        brands = ["Amul", "FreshFarm", "Britannia", "Nandini", "Haldiram", "PaperBoat", "Maggi", "Tata", "Dove", "SurfExcel"]
        product_nouns = {
            1: ["Organic Tomatoes 500g", "Red Onions 1kg", "Hass Avocado 2pc", "Baby Spinach 250g", "Alphonso Mango 1kg", "Coriander Bunch"],
            2: ["Toned Milk 1L", "Greek Yogurt 400g", "Farm Fresh Eggs 12pc", "Salted Butter 500g", "Paneer Block 200g"],
            3: ["Masala Potato Chips", "Cold Brew Coffee 250ml", "Sparkling Water 500ml", "Roasted Almonds 200g", "Dark Chocolate Bar"],
            4: ["2-Min Masala Noodles", "Instant Poha Cup", "Frozen Veg Momos 10pc", "Ready Butter Chicken", "Oats Masala 400g"],
            5: ["Moisturizing Body Wash", "Herbal Shampoo 340ml", "Sunscreen SPF 50", "Mint Toothpaste 150g"],
            6: ["Liquid Detergent 1L", "Dishwash Gel 500ml", "Kitchen Paper Towels", "Floor Disinfectant 1L"],
        }
        products_data = []
        product_price_map: dict[int, float] = {}
        pid = 1
        for cat_id in range(1, 7):
            for idx in range(20):
                noun = product_nouns[cat_id][idx % len(product_nouns[cat_id])]
                brand = brands[(pid + idx) % len(brands)]
                mrp = round(rng.uniform(35.0, 650.0), 2)
                selling = round(mrp * rng.uniform(0.82, 0.98), 2)
                products_data.append(
                    (
                        pid,
                        f"SKU-{cat_id:02d}-{pid:04d}",
                        f"{brand} {noun}",
                        brand,
                        cat_id,
                        mrp,
                        selling,
                        1 if cat_id in (1, 2) else 0,
                    )
                )
                product_price_map[pid] = selling
                pid += 1
        cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?)", products_data)
        num_products = len(products_data)

        # 6. Riders (240)
        vehicle_variants = ["EV-Scooter", "ev_scooter", "Petrol Bike", "petrol_bike", "Bicycle"]
        rider_status_variants = ["ACTIVE", "active", "On-Leave", "INACTIVE"]
        riders_data = []
        riders_by_store: dict[int, list[int]] = {s: [] for s in range(1, num_stores + 1)}
        for rid in range(1, 241):
            home_store = ((rid - 1) % num_stores) + 1
            city_id = store_city_map[home_store]
            onb = (date(2023, 2, 1) + timedelta(days=rng.randint(0, 950))).isoformat()
            rating = round(rng.uniform(3.6, 5.0), 2) if rng.random() > 0.04 else None
            riders_data.append(
                (
                    rid,
                    f"{rng.choice(first_names)} {rng.choice(last_names)} #{rid}",
                    city_id,
                    home_store,
                    rng.choices(vehicle_variants, weights=[35, 15, 30, 10, 10])[0],
                    onb,
                    rating,
                    rng.choices(rider_status_variants, weights=[55, 25, 10, 10])[0],
                )
            )
            riders_by_store[home_store].append(rid)
        cur.executemany("INSERT INTO riders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", riders_data)

        # Anchor timeline around 2026-10-01 .. 2026-12-01 so "last 30 days / last quarter" queries hit rich data
        base_dt = datetime(2026, 6, 1, 7, 0, 0)
        stores_by_city: dict[int, list[int]] = {c: [] for c in range(1, 7)}
        for sid, cid in store_city_map.items():
            stores_by_city[cid].append(sid)

        # 7. Orders (18,000) + 8. Order Items (~32,000)
        status_variants = ["DELIVERED", "delivered", "CANCELLED", "cancelled", "RTO", "PENDING"]
        status_weights = [58, 22, 9, 4, 4, 3]
        payment_variants = ["UPI", "upi", "CARD", "COD", None]
        payment_weights = [45, 15, 22, 15, 3]

        orders_data = []
        order_items_data = []
        item_id = 1

        for oid in range(1, 18001):
            cust_id = rng.randint(1, 3000)
            cid = customer_city_map[cust_id]
            store_id = rng.choice(stores_by_city[cid])
            status = rng.choices(status_variants, weights=status_weights)[0]
            is_cancelled = status.upper() == "CANCELLED"
            is_pending = status.upper() == "PENDING"
            rider_id = None if is_cancelled and rng.random() < 0.7 else rng.choice(riders_by_store[store_id])

            created_dt = base_dt + timedelta(
                days=rng.randint(0, 183),
                hours=rng.randint(0, 16),
                minutes=rng.randint(0, 59),
            )
            promised = rng.choice([10, 12, 15, 20])
            if status.upper() == "DELIVERED":
                actual = max(6, promised + rng.randint(-4, 14))
                delivered_str: str | None = (created_dt + timedelta(minutes=actual)).strftime("%Y-%m-%d %H:%M:%S")
            else:
                actual = None
                delivered_str = None

            n_items = rng.choices([1, 2, 3], weights=[40, 42, 18])[0]
            chosen_products = rng.sample(range(1, num_products + 1), k=n_items)
            gross = 0.0
            for prod_id in chosen_products:
                qty = rng.choices([1, 2, 3], weights=[72, 22, 6])[0]
                uprice = product_price_map[prod_id]
                item_disc = round(uprice * qty * rng.choice([0.0, 0.0, 0.05, 0.1]), 2)
                gross += uprice * qty
                order_items_data.append((item_id, oid, prod_id, qty, uprice, item_disc))
                item_id += 1

            gross = round(gross, 2)
            discount = round(gross * rng.choices([0.0, 0.05, 0.10, 0.15], weights=[45, 25, 20, 10])[0], 2)
            if status.upper() == "RTO":
                refund = round(gross - discount, 2)
            elif status.upper() == "DELIVERED" and rng.random() < 0.06:
                refund = round(rng.uniform(20.0, min(150.0, gross)), 2)
            else:
                refund = 0.0
            delivery_fee = 0.0 if gross >= 299.0 else 25.0
            surge_fee = 15.0 if created_dt.hour >= 19 and rng.random() < 0.35 else 0.0
            if is_pending:
                refund = 0.0

            orders_data.append(
                (
                    oid,
                    cust_id,
                    store_id,
                    rider_id,
                    status,
                    rng.choices(payment_variants, weights=payment_weights)[0],
                    gross,
                    discount,
                    refund,
                    delivery_fee,
                    surge_fee,
                    created_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    delivered_str,
                    promised,
                    actual,
                )
            )

        cur.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            orders_data,
        )
        cur.executemany(
            "INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?)",
            order_items_data,
        )

        # 9. Inventory Snapshots (4,200 rows with composite PK)
        snapshot_dates = ["2026-11-01", "2026-11-15", "2026-11-30"]
        inventory_data = []
        for s_date in snapshot_dates:
            for sid in range(1, num_stores + 1):
                sampled_prods = rng.sample(range(1, num_products + 1), k=45)
                for pid_val in sampled_prods:
                    reorder = rng.randint(10, 30)
                    stock = rng.randint(0, 160)
                    inventory_data.append((sid, pid_val, s_date, stock, reorder))
        cur.executemany("INSERT INTO inventory_snapshots VALUES (?, ?, ?, ?, ?)", inventory_data)

        # 10. Rider Payouts (2,880 rows = 240 riders * 12 weeks)
        payout_weeks = [(date(2026, 9, 7) + timedelta(days=7 * w)).isoformat() for w in range(12)]
        payout_status_variants = ["PAID", "paid", "PENDING", "HOLD"]
        payouts_data = []
        payout_id = 1
        for rid in range(1, 241):
            for wk in payout_weeks:
                base_pay = round(rng.uniform(3200.0, 6800.0), 2)
                incentive = round(rng.uniform(250.0, 2200.0), 2)
                penalty = round(rng.choice([0.0, 0.0, 0.0, 150.0, 350.0]), 2)
                pstatus = rng.choices(payout_status_variants, weights=[60, 22, 12, 6])[0]
                payouts_data.append((payout_id, rid, wk, base_pay, incentive, penalty, pstatus))
                payout_id += 1
        cur.executemany("INSERT INTO rider_payouts VALUES (?, ?, ?, ?, ?, ?, ?)", payouts_data)

        conn.commit()
        counts = {
            "cities": len(cities_data),
            "dark_stores": len(stores_data),
            "customers": len(customers_data),
            "categories": len(categories_data),
            "products": len(products_data),
            "riders": len(riders_data),
            "orders": len(orders_data),
            "order_items": len(order_items_data),
            "inventory_snapshots": len(inventory_data),
            "rider_payouts": len(payouts_data),
        }
        return counts
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed SQLPilot dirty quick-commerce SQLite DB.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "enterprise_quickcommerce.sqlite",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    counts = seed_database(args.output, seed=args.seed)
    total = sum(counts.values())
    print(f"Seeded {args.output} ({total:,} total rows): {counts}")


if __name__ == "__main__":
    main()
