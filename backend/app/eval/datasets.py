from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from app.core_schema.introspector import introspect_sqlite
from app.core_schema.models import DatabaseSchema
from data.seed_enterprise_db import seed_database


@dataclass(slots=True)
class EvalExample:
    example_id: str
    suite: str  # "spider_clean" | "enterprise_dirty"
    db_id: str
    question: str
    gold_sql: str
    difficulty: str = "medium"
    source: str = "bundled"


def load_enterprise_benchmark(data_dir: Path) -> tuple[dict[str, DatabaseSchema], list[EvalExample]]:
    """Load the 60-query dirty Enterprise Quick-Commerce benchmark (BIRD-style business rules & dirty values)."""
    db_path = data_dir / "enterprise_quickcommerce.sqlite"
    if not db_path.exists():
        seed_database(db_path, seed=42)
    schema = introspect_sqlite("enterprise_quickcommerce", db_path)

    raw_cases: list[tuple[str, str, str, str]] = [
        # (id, difficulty, question, gold_sql)
        ("ent_01", "easy", "How many cities are registered in the database?", "SELECT COUNT(*) FROM cities"),
        ("ent_02", "easy", "List all city names and their 3-letter city codes ordered by city_id.", "SELECT city_name, city_code FROM cities ORDER BY city_id"),
        ("ent_03", "easy", "How many dark stores are currently active?", "SELECT COUNT(*) FROM dark_stores WHERE is_active = 1"),
        ("ent_04", "easy", "What is the total number of products per category_name?", "SELECT c.category_name, COUNT(p.product_id) AS product_count FROM categories c JOIN products p ON c.category_id = p.category_id GROUP BY c.category_name ORDER BY product_count DESC"),
        ("ent_05", "medium", "How many dark stores are located in Bangalore?", "SELECT COUNT(*) FROM dark_stores ds JOIN cities c ON ds.city_id = c.city_id WHERE c.city_code = 'BLR'"),
        ("ent_06", "medium", "What is the total net GMV across all delivered orders?", "SELECT ROUND(SUM(gross_amount - discount_amount - refund_amount), 2) AS net_gmv FROM orders WHERE UPPER(order_status) = 'DELIVERED'"),
        ("ent_07", "medium", "Show net GMV of delivered orders by canonical city name ordered descending.", "SELECT c.city_name, ROUND(SUM(o.gross_amount - o.discount_amount - o.refund_amount), 2) AS net_gmv FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY c.city_name ORDER BY net_gmv DESC"),
        ("ent_08", "medium", "How many delivered orders were placed in Koramangala?", "SELECT COUNT(*) FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id WHERE UPPER(o.order_status) = 'DELIVERED' AND ds.locality LIKE 'Koramangala%'"),
        ("ent_09", "medium", "How many Gold membership tier customers are there (including all casing variants)?", "SELECT COUNT(*) FROM customers WHERE UPPER(membership_tier) = 'GOLD'"),
        ("ent_00", "medium", "What is the average rating of active riders using an EV scooter?", "SELECT ROUND(AVG(rating), 2) FROM riders WHERE UPPER(status) = 'ACTIVE' AND LOWER(REPLACE(vehicle_type, '_', '-')) = 'ev-scooter' AND rating IS NOT NULL"),
        ("ent_11", "medium", "Count orders by normalized payment_method (uppercase), excluding NULL payment methods.", "SELECT UPPER(payment_method) AS method, COUNT(*) AS cnt FROM orders WHERE payment_method IS NOT NULL GROUP BY UPPER(payment_method) ORDER BY cnt DESC"),
        ("ent_12", "medium", "How many delivered orders breached their promised SLA minutes?", "SELECT COUNT(*) FROM orders WHERE UPPER(order_status) = 'DELIVERED' AND actual_minutes > promised_minutes"),
        ("ent_13", "hard", "What is the SLA breach percentage among delivered orders in each city?", "SELECT c.city_name, ROUND(100.0 * SUM(CASE WHEN o.actual_minutes > o.promised_minutes THEN 1 ELSE 0 END) / COUNT(*), 2) AS breach_pct FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY c.city_name ORDER BY breach_pct DESC"),
        ("ent_14", "hard", "Top 5 products by total quantity sold across delivered orders.", "SELECT p.product_name, SUM(oi.quantity) AS total_qty FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY p.product_id, p.product_name ORDER BY total_qty DESC LIMIT 5"),
        ("ent_15", "hard", "Total net GMV contributed by Gold customers per city.", "SELECT c.city_name, ROUND(SUM(o.gross_amount - o.discount_amount - o.refund_amount), 2) AS gold_net_gmv FROM orders o JOIN customers cust ON o.customer_id = cust.customer_id JOIN cities c ON cust.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' AND UPPER(cust.membership_tier) = 'GOLD' GROUP BY c.city_name ORDER BY gold_net_gmv DESC"),
        ("ent_16", "medium", "Total net rider payouts grouped by uppercase payout_status.", "SELECT UPPER(payout_status) AS status, ROUND(SUM(base_pay + incentive_pay - penalty_deduction), 2) AS net_payout FROM rider_payouts GROUP BY UPPER(payout_status) ORDER BY net_payout DESC"),
        ("ent_17", "medium", "Which 5 dark stores have the highest number of low-stock snapshots (stock_qty < reorder_level) on 2026-11-30?", "SELECT ds.store_name, COUNT(*) AS low_stock_skus FROM inventory_snapshots inv JOIN dark_stores ds ON inv.store_id = ds.store_id WHERE inv.snapshot_date = '2026-11-30' AND inv.stock_qty < inv.reorder_level GROUP BY ds.store_id, ds.store_name ORDER BY low_stock_skus DESC LIMIT 5"),
        ("ent_18", "medium", "Total surge_fee collected per city on delivered orders.", "SELECT c.city_name, ROUND(SUM(o.surge_fee), 2) AS total_surge FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY c.city_name ORDER BY total_surge DESC"),
        ("ent_19", "hard", "Revenue from Fresh Produce category products on delivered orders.", "SELECT ROUND(SUM(oi.quantity * oi.unit_price - oi.item_discount), 2) AS fresh_rev FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id JOIN categories cat ON p.category_id = cat.category_id WHERE UPPER(o.order_status) = 'DELIVERED' AND cat.category_name = 'Fresh Produce'"),
        ("ent_20", "medium", "Count of RTO orders and total refund amount in Mumbai.", "SELECT COUNT(*) AS rto_count, ROUND(SUM(o.refund_amount), 2) AS total_refund FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'RTO' AND c.city_code = 'BOM'"),
        ("ent_21", "easy", "How many perishable products are in the catalog?", "SELECT COUNT(*) FROM products WHERE is_perishable = 1"),
        ("ent_22", "medium", "What is the average capacity_orders_hr of dark stores in Tier-1 cities?", "SELECT ROUND(AVG(ds.capacity_orders_hr), 2) FROM dark_stores ds JOIN cities c ON ds.city_id = c.city_id WHERE c.tier = 'Tier-1'"),
        ("ent_23", "medium", "How many customers have churned (is_churned = 1) in Hyderabad?", "SELECT COUNT(*) FROM customers cust JOIN cities c ON cust.city_id = c.city_id WHERE cust.is_churned = 1 AND c.city_code = 'HYD'"),
        ("ent_24", "hard", "Top 5 brands by gross item sales (quantity * unit_price) on delivered orders.", "SELECT p.brand, ROUND(SUM(oi.quantity * oi.unit_price), 2) AS brand_sales FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY p.brand ORDER BY brand_sales DESC LIMIT 5"),
        ("ent_25", "medium", "Monthly delivered order count and net GMV across 2026.", "SELECT SUBSTR(created_at, 1, 7) AS order_month, COUNT(*) AS order_cnt, ROUND(SUM(gross_amount - discount_amount - refund_amount), 2) AS net_gmv FROM orders WHERE UPPER(order_status) = 'DELIVERED' GROUP BY SUBSTR(created_at, 1, 7) ORDER BY order_month"),
        ("ent_26", "medium", "Average delivery_fee and average actual_minutes for delivered orders by city.", "SELECT c.city_name, ROUND(AVG(o.delivery_fee), 2) AS avg_fee, ROUND(AVG(o.actual_minutes), 2) AS avg_mins FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY c.city_name ORDER BY avg_mins"),
        ("ent_27", "hard", "Top 5 riders by total net payout earned.", "SELECT r.rider_name, ROUND(SUM(rp.base_pay + rp.incentive_pay - rp.penalty_deduction), 2) AS total_payout FROM rider_payouts rp JOIN riders r ON rp.rider_id = r.rider_id GROUP BY r.rider_id, r.rider_name ORDER BY total_payout DESC LIMIT 5"),
        ("ent_28", "medium", "How many orders were cancelled in Pune?", "SELECT COUNT(*) FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'CANCELLED' AND c.city_code = 'PNQ'"),
        ("ent_29", "medium", "What is the total stock_qty of Dairy & Eggs products on 2026-11-30?", "SELECT SUM(inv.stock_qty) FROM inventory_snapshots inv JOIN products p ON inv.product_id = p.product_id JOIN categories cat ON p.category_id = cat.category_id WHERE inv.snapshot_date = '2026-11-30' AND cat.category_name = 'Dairy & Eggs'"),
        ("ent_30", "hard", "Which membership tier has the highest average order gross_amount on delivered orders?", "SELECT UPPER(COALESCE(cust.membership_tier, 'UNKNOWN')) AS tier FROM orders o JOIN customers cust ON o.customer_id = cust.customer_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY UPPER(COALESCE(cust.membership_tier, 'UNKNOWN')) ORDER BY AVG(o.gross_amount) DESC LIMIT 1"),
        ("ent_31", "easy", "List all parent categories and their average margin_pct.", "SELECT parent_category, ROUND(AVG(margin_pct), 2) AS avg_margin FROM categories GROUP BY parent_category ORDER BY avg_margin DESC"),
        ("ent_32", "medium", "How many riders are currently On-Leave or INACTIVE?", "SELECT COUNT(*) FROM riders WHERE UPPER(status) IN ('ON-LEAVE', 'INACTIVE')"),
        ("ent_33", "hard", "Top 3 cities by count of delivered orders paid via UPI.", "SELECT c.city_name, COUNT(*) AS upi_orders FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' AND UPPER(o.payment_method) = 'UPI' GROUP BY c.city_name ORDER BY upi_orders DESC LIMIT 3"),
        ("ent_34", "medium", "Total penalty_deduction across all rider payouts in New Delhi.", "SELECT ROUND(SUM(rp.penalty_deduction), 2) FROM rider_payouts rp JOIN riders r ON rp.rider_id = r.rider_id JOIN cities c ON r.city_id = c.city_id WHERE c.city_code = 'DEL'"),
        ("ent_35", "medium", "How many customers have missing (NULL) phone numbers?", "SELECT COUNT(*) FROM customers WHERE phone IS NULL"),
        ("ent_36", "hard", "Top 5 dark stores by delivered net GMV.", "SELECT ds.store_name, ROUND(SUM(o.gross_amount - o.discount_amount - o.refund_amount), 2) AS net_gmv FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY ds.store_id, ds.store_name ORDER BY net_gmv DESC LIMIT 5"),
        ("ent_37", "medium", "Count of active dark stores per city tier.", "SELECT c.tier, COUNT(*) AS store_cnt FROM dark_stores ds JOIN cities c ON ds.city_id = c.city_id WHERE ds.is_active = 1 GROUP BY c.tier"),
        ("ent_38", "hard", "Average discount percentage (discount_amount / gross_amount * 100) on delivered orders by city.", "SELECT c.city_name, ROUND(AVG(100.0 * o.discount_amount / NULLIF(o.gross_amount, 0)), 2) AS avg_disc_pct FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY c.city_name ORDER BY avg_disc_pct DESC"),
        ("ent_39", "medium", "Total quantity sold per category on delivered orders.", "SELECT cat.category_name, SUM(oi.quantity) AS total_qty FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id JOIN categories cat ON p.category_id = cat.category_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY cat.category_name ORDER BY total_qty DESC"),
        ("ent_40", "hard", "How many distinct customers placed at least 5 delivered orders?", "SELECT COUNT(*) FROM (SELECT customer_id FROM orders WHERE UPPER(order_status) = 'DELIVERED' GROUP BY customer_id HAVING COUNT(*) >= 5)"),
    ]

    examples = [
        EvalExample(
            example_id=eid,
            suite="enterprise_dirty",
            db_id="enterprise_quickcommerce",
            question=q,
            gold_sql=sql,
            difficulty=diff,
            source="enterprise_quickcommerce_sqlite",
        )
        for eid, diff, q, sql in raw_cases
    ]
    return {"enterprise_quickcommerce": schema}, examples


def _seed_spider_clean_dbs(bench_dir: Path) -> tuple[dict[str, DatabaseSchema], list[EvalExample]]:
    """Create 3 clean multi-table Spider-equivalent relational benchmark DBs with 30 diverse queries."""
    bench_dir.mkdir(parents=True, exist_ok=True)
    schemas: dict[str, DatabaseSchema] = {}
    examples: list[EvalExample] = []

    # DB 1: spider_university (students, departments, courses, enrollments, instructors)
    uni_path = bench_dir / "spider_university.sqlite"
    if not uni_path.exists():
        conn = sqlite3.connect(uni_path)
        conn.executescript(
            """
            CREATE TABLE departments (dept_id INTEGER PRIMARY KEY, dept_name TEXT NOT NULL, building TEXT NOT NULL, budget REAL NOT NULL);
            CREATE TABLE instructors (instructor_id INTEGER PRIMARY KEY, name TEXT NOT NULL, dept_id INTEGER REFERENCES departments(dept_id), salary REAL NOT NULL);
            CREATE TABLE students (student_id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, dept_id INTEGER REFERENCES departments(dept_id), gpa REAL NOT NULL, grad_year INTEGER NOT NULL);
            CREATE TABLE courses (course_id INTEGER PRIMARY KEY, course_code TEXT NOT NULL, title TEXT NOT NULL, credits INTEGER NOT NULL, dept_id INTEGER REFERENCES departments(dept_id), instructor_id INTEGER REFERENCES instructors(instructor_id));
            CREATE TABLE enrollments (enrollment_id INTEGER PRIMARY KEY, student_id INTEGER REFERENCES students(student_id), course_id INTEGER REFERENCES courses(course_id), semester TEXT NOT NULL, grade_points REAL NOT NULL);

            INSERT INTO departments VALUES (1, 'Computer Science', 'Turing Hall', 950000), (2, 'Mathematics', 'Euler Hall', 620000), (3, 'Physics', 'Newton Hall', 780000), (4, 'Economics', 'Smith Hall', 540000);
            INSERT INTO instructors VALUES (1, 'Dr. Ada Lovelace', 1, 145000), (2, 'Dr. Alan Turing', 1, 160000), (3, 'Dr. Emmy Noether', 2, 138000), (4, 'Dr. Richard Feynman', 3, 152000), (5, 'Dr. Amartya Sen', 4, 140000);
            INSERT INTO students VALUES (1, 'Alice Kim', 1, 3.9, 2026), (2, 'Bob Patel', 1, 3.5, 2027), (3, 'Carol Wu', 2, 3.8, 2026), (4, 'David Singh', 3, 3.2, 2027), (5, 'Eva Roy', 4, 3.7, 2026), (6, 'Frank Das', 1, 3.4, 2028);
            INSERT INTO courses VALUES (1, 'CS101', 'Algorithms', 4, 1, 1), (2, 'CS201', 'Database Systems', 4, 1, 2), (3, 'MATH202', 'Abstract Algebra', 3, 2, 3), (4, 'PHYS105', 'Quantum Mechanics', 4, 3, 4), (5, 'ECON110', 'Macroeconomics', 3, 4, 5);
            INSERT INTO enrollments VALUES (1, 1, 1, 'Fall2026', 4.0), (2, 1, 2, 'Fall2026', 3.9), (3, 2, 1, 'Fall2026', 3.4), (4, 2, 2, 'Fall2026', 3.6), (5, 3, 3, 'Fall2026', 3.8), (6, 4, 4, 'Fall2026', 3.1), (7, 5, 5, 'Fall2026', 3.7), (8, 6, 1, 'Fall2026', 3.3), (9, 3, 1, 'Fall2026', 3.9);
            """
        )
        conn.commit()
        conn.close()
    schemas["spider_university"] = introspect_sqlite("spider_university", uni_path)

    # DB 2: spider_flights (airlines, airports, routes, flights)
    flt_path = bench_dir / "spider_flights.sqlite"
    if not flt_path.exists():
        conn = sqlite3.connect(flt_path)
        conn.executescript(
            """
            CREATE TABLE airlines (airline_id INTEGER PRIMARY KEY, airline_name TEXT NOT NULL, country TEXT NOT NULL, iata_code TEXT NOT NULL);
            CREATE TABLE airports (airport_code TEXT PRIMARY KEY, airport_name TEXT NOT NULL, city TEXT NOT NULL, country TEXT NOT NULL);
            CREATE TABLE flights (flight_id INTEGER PRIMARY KEY, airline_id INTEGER REFERENCES airlines(airline_id), origin_code TEXT REFERENCES airports(airport_code), dest_code TEXT REFERENCES airports(airport_code), distance_km INTEGER NOT NULL, duration_mins INTEGER NOT NULL, ticket_price REAL NOT NULL);

            INSERT INTO airlines VALUES (1, 'SkyIndia', 'India', 'SI'), (2, 'AeroEuro', 'Germany', 'AE'), (3, 'PacificAir', 'USA', 'PA');
            INSERT INTO airports VALUES ('BLR', 'Kempegowda Intl', 'Bengaluru', 'India'), ('DEL', 'Indira Gandhi Intl', 'New Delhi', 'India'), ('BOM', 'Chhatrapati Shivaji', 'Mumbai', 'India'), ('FRA', 'Frankfurt Main', 'Frankfurt', 'Germany'), ('SFO', 'San Francisco Intl', 'San Francisco', 'USA');
            INSERT INTO flights VALUES (1, 1, 'BLR', 'DEL', 1740, 165, 6500), (2, 1, 'BLR', 'BOM', 840, 95, 4200), (3, 1, 'DEL', 'BOM', 1148, 125, 5100), (4, 2, 'DEL', 'FRA', 6120, 490, 42000), (5, 2, 'BOM', 'FRA', 6560, 520, 44500), (6, 3, 'FRA', 'SFO', 9150, 680, 68000);
            """
        )
        conn.commit()
        conn.close()
    schemas["spider_flights"] = introspect_sqlite("spider_flights", flt_path)

    # DB 3: spider_music (artists, albums, tracks, playlists, playlist_tracks)
    mus_path = bench_dir / "spider_music.sqlite"
    if not mus_path.exists():
        conn = sqlite3.connect(mus_path)
        conn.executescript(
            """
            CREATE TABLE artists (artist_id INTEGER PRIMARY KEY, artist_name TEXT NOT NULL, genre TEXT NOT NULL, country TEXT NOT NULL);
            CREATE TABLE albums (album_id INTEGER PRIMARY KEY, title TEXT NOT NULL, artist_id INTEGER REFERENCES artists(artist_id), release_year INTEGER NOT NULL);
            CREATE TABLE tracks (track_id INTEGER PRIMARY KEY, track_name TEXT NOT NULL, album_id INTEGER REFERENCES albums(album_id), duration_sec INTEGER NOT NULL, unit_price REAL NOT NULL);
            CREATE TABLE playlists (playlist_id INTEGER PRIMARY KEY, playlist_name TEXT NOT NULL);
            CREATE TABLE playlist_tracks (playlist_id INTEGER REFERENCES playlists(playlist_id), track_id INTEGER REFERENCES tracks(track_id), PRIMARY KEY (playlist_id, track_id));

            INSERT INTO artists VALUES (1, 'A.R. Rahman', 'Soundtrack', 'India'), (2, 'Daft Punk', 'Electronic', 'France'), (3, 'Miles Davis', 'Jazz', 'USA');
            INSERT INTO albums VALUES (1, 'Roja', 1, 1992), (2, 'Discovery', 2, 2001), (3, 'Random Access Memories', 2, 2013), (4, 'Kind of Blue', 3, 1959);
            INSERT INTO tracks VALUES (1, 'Chinna Chinna Aasai', 1, 290, 1.29), (2, 'One More Time', 2, 320, 1.49), (3, 'Harder Better Faster', 2, 224, 1.29), (4, 'Get Lucky', 3, 369, 1.49), (5, 'So What', 4, 562, 1.99);
            INSERT INTO playlists VALUES (1, 'Focus Coding'), (2, 'Late Night Jazz');
            INSERT INTO playlist_tracks VALUES (1, 2), (1, 3), (1, 4), (2, 5);
            """
        )
        conn.commit()
        conn.close()
    schemas["spider_music"] = introspect_sqlite("spider_music", mus_path)

    spider_cases: list[tuple[str, str, str, str, str]] = [
        ("sp_01", "spider_university", "easy", "How many students are in each department name?", "SELECT d.dept_name, COUNT(s.student_id) FROM departments d LEFT JOIN students s ON d.dept_id = s.dept_id GROUP BY d.dept_name ORDER BY COUNT(s.student_id) DESC"),
        ("sp_02", "spider_university", "easy", "What is the average GPA of Computer Science students?", "SELECT ROUND(AVG(s.gpa), 2) FROM students s JOIN departments d ON s.dept_id = d.dept_id WHERE d.dept_name = 'Computer Science'"),
        ("sp_03", "spider_university", "medium", "List course titles and their instructor names.", "SELECT c.title, i.name FROM courses c JOIN instructors i ON c.instructor_id = i.instructor_id ORDER BY c.course_id"),
        ("sp_04", "spider_university", "medium", "Which department has the highest instructor average salary?", "SELECT d.dept_name FROM departments d JOIN instructors i ON d.dept_id = i.dept_id GROUP BY d.dept_name ORDER BY AVG(i.salary) DESC LIMIT 1"),
        ("sp_05", "spider_university", "hard", "Find names of students enrolled in Database Systems.", "SELECT s.full_name FROM students s JOIN enrollments e ON s.student_id = e.student_id JOIN courses c ON e.course_id = c.course_id WHERE c.title = 'Database Systems' ORDER BY s.full_name"),
        ("sp_06", "spider_university", "hard", "Count how many students are enrolled in each course title.", "SELECT c.title, COUNT(e.student_id) AS enrolled_cnt FROM courses c JOIN enrollments e ON c.course_id = e.course_id GROUP BY c.title ORDER BY enrolled_cnt DESC"),
        ("sp_07", "spider_university", "medium", "Find the building and budget of the Physics department.", "SELECT building, budget FROM departments WHERE dept_name = 'Physics'"),
        ("sp_08", "spider_university", "hard", "Which student achieved the highest average grade_points across enrollments?", "SELECT s.full_name FROM students s JOIN enrollments e ON s.student_id = e.student_id GROUP BY s.student_id, s.full_name ORDER BY AVG(e.grade_points) DESC LIMIT 1"),
        ("sp_09", "spider_university", "easy", "How many courses carry 4 credits?", "SELECT COUNT(*) FROM courses WHERE credits = 4"),
        ("sp_10", "spider_university", "medium", "List names and salaries of instructors whose salary is above 145000 ordered by salary descending.", "SELECT name, salary FROM instructors WHERE salary > 145000 ORDER BY salary DESC"),
        ("sp_11", "spider_flights", "easy", "How many flights does each airline operate?", "SELECT a.airline_name, COUNT(f.flight_id) AS flight_cnt FROM airlines a JOIN flights f ON a.airline_id = f.airline_id GROUP BY a.airline_name ORDER BY flight_cnt DESC"),
        ("sp_12", "spider_flights", "medium", "Find all flights departing from Bengaluru (origin_code BLR) with destination airport name and ticket_price.", "SELECT ap.airport_name, f.ticket_price FROM flights f JOIN airports ap ON f.dest_code = ap.airport_code WHERE f.origin_code = 'BLR' ORDER BY f.ticket_price"),
        ("sp_13", "spider_flights", "medium", "What is the average distance_km and average ticket_price for SkyIndia flights?", "SELECT ROUND(AVG(f.distance_km), 2), ROUND(AVG(f.ticket_price), 2) FROM flights f JOIN airlines a ON f.airline_id = a.airline_id WHERE a.airline_name = 'SkyIndia'"),
        ("sp_14", "spider_flights", "hard", "Which flight has the longest duration_mins, including airline_name and origin/dest codes?", "SELECT a.airline_name, f.origin_code, f.dest_code, f.duration_mins FROM flights f JOIN airlines a ON f.airline_id = a.airline_id ORDER BY f.duration_mins DESC LIMIT 1"),
        ("sp_15", "spider_flights", "easy", "List airport_code, airport_name, and city for all airports in India.", "SELECT airport_code, airport_name, city FROM airports WHERE country = 'India' ORDER BY airport_code"),
        ("sp_16", "spider_flights", "medium", "Total ticket_price sum across flights arriving at Frankfurt (FRA).", "SELECT SUM(ticket_price) FROM flights WHERE dest_code = 'FRA'"),
        ("sp_17", "spider_flights", "hard", "Find distinct destination cities served by AeroEuro.", "SELECT DISTINCT ap.city FROM flights f JOIN airlines a ON f.airline_id = a.airline_id JOIN airports ap ON f.dest_code = ap.airport_code WHERE a.airline_name = 'AeroEuro' ORDER BY ap.city"),
        ("sp_18", "spider_flights", "medium", "Which airline has the highest average ticket_price?", "SELECT a.airline_name FROM airlines a JOIN flights f ON a.airline_id = f.airline_id GROUP BY a.airline_name ORDER BY AVG(f.ticket_price) DESC LIMIT 1"),
        ("sp_19", "spider_music", "easy", "How many tracks are in each album title?", "SELECT al.title, COUNT(t.track_id) FROM albums al JOIN tracks t ON al.album_id = t.album_id GROUP BY al.title ORDER BY COUNT(t.track_id) DESC"),
        ("sp_20", "spider_music", "medium", "List all track names in the 'Focus Coding' playlist.", "SELECT t.track_name FROM tracks t JOIN playlist_tracks pt ON t.track_id = pt.track_id JOIN playlists p ON pt.playlist_id = p.playlist_id WHERE p.playlist_name = 'Focus Coding' ORDER BY t.track_id"),
        ("sp_21", "spider_music", "medium", "What is the total duration_sec of tracks by Daft Punk?", "SELECT SUM(t.duration_sec) FROM tracks t JOIN albums al ON t.album_id = al.album_id JOIN artists ar ON al.artist_id = ar.artist_id WHERE ar.artist_name = 'Daft Punk'"),
        ("sp_22", "spider_music", "easy", "Which album title was released most recently?", "SELECT title FROM albums ORDER BY release_year DESC LIMIT 1"),
        ("sp_23", "spider_music", "medium", "Find artist names and album titles released before 2005.", "SELECT ar.artist_name, al.title FROM artists ar JOIN albums al ON ar.artist_id = al.artist_id WHERE al.release_year < 2005 ORDER BY al.release_year"),
        ("sp_24", "spider_music", "hard", "What is the total unit_price of tracks in each playlist?", "SELECT p.playlist_name, ROUND(SUM(t.unit_price), 2) AS total_price FROM playlists p JOIN playlist_tracks pt ON p.playlist_id = pt.playlist_id JOIN tracks t ON pt.track_id = t.track_id GROUP BY p.playlist_name ORDER BY total_price DESC"),
    ]

    for eid, db_id, diff, q, sql in spider_cases:
        examples.append(
            EvalExample(
                example_id=eid,
                suite="spider_clean",
                db_id=db_id,
                question=q,
                gold_sql=sql,
                difficulty=diff,
                source="bundled_spider_equivalent",
            )
        )

    return schemas, examples
