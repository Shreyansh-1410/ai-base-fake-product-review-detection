from contextlib import contextmanager
import sqlite3
import json
import logging
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional

logger = logging.getLogger("reviewguard.sqlite_db")

def get_db_path() -> str:
    # 1. Try standard data directory
    standard_dir = Path(__file__).resolve().parent.parent / "data"
    try:
        standard_dir.mkdir(parents=True, exist_ok=True)
        test_file = standard_dir / ".write_test"
        test_file.write_text("1")
        test_file.unlink()
        return str(standard_dir / "reviewguard.db")
    except (OSError, PermissionError):
        pass

    # 2. Try /tmp for serverless (Vercel, AWS Lambda)
    try:
        tmp_dir = Path("/tmp/reviewguard_data")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        return str(tmp_dir / "reviewguard.db")
    except Exception:
        pass

    # 3. In-memory fallback
    return ":memory:"

DB_PATH = get_db_path()

@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    """Initializes the SQLite schema for persistent analysis reports."""
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS analysis_history (
                    analysis_id TEXT PRIMARY KEY,
                    product_name TEXT NOT NULL,
                    product_url TEXT,
                    platform TEXT DEFAULT 'E-Commerce Platform',
                    brand TEXT,
                    image_url TEXT,
                    product_rating REAL,
                    total_reviews INTEGER NOT NULL,
                    genuine_count INTEGER DEFAULT 0,
                    fake_count INTEGER DEFAULT 0,
                    suspicious_count INTEGER DEFAULT 0,
                    genuine_percentage REAL DEFAULT 0.0,
                    fake_percentage REAL DEFAULT 0.0,
                    suspicious_percentage REAL DEFAULT 0.0,
                    review_trust_score REAL,
                    review_trust_category TEXT,
                    model_name TEXT DEFAULT 'Logistic Regression',
                    summary_json TEXT,
                    full_data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON analysis_history (created_at DESC)")
            conn.commit()
        logger.info("SQLite database initialized at: %s", DB_PATH)
    except Exception as e:
        logger.warning("SQLite initialization skipped: %s", e)

def save_analysis_record(analysis_data: Dict[str, Any]) -> str:
    """Saves or updates a full analysis report record in SQLite."""
    analysis_id = analysis_data.get("analysis_id")
    summary = analysis_data.get("summary", {})
    product_name = analysis_data.get("product_name", "Unknown Product")
    product_url = analysis_data.get("product_url", "")
    platform = analysis_data.get("platform", "E-Commerce Platform")
    brand = analysis_data.get("brand", "")
    image_url = analysis_data.get("image_url", "")
    product_rating = analysis_data.get("product_rating")
    model_name = analysis_data.get("model_name", "Logistic Regression")
    
    total = summary.get("total_reviews", len(analysis_data.get("reviews", [])))
    genuine = summary.get("genuine_count", 0)
    fake = summary.get("fake_count", summary.get("suspicious_count", 0))
    suspicious = summary.get("suspicious_count", summary.get("uncertain_count", 0))
    
    gen_pct = round((genuine / total) * 100, 1) if total > 0 else 0.0
    fake_pct = round((fake / total) * 100, 1) if total > 0 else 0.0
    sus_pct = round((suspicious / total) * 100, 1) if total > 0 else 0.0
    
    trust_score = summary.get("review_trust_score")
    trust_cat = summary.get("review_trust_category", "Unspecified")
    
    created_at = analysis_data.get("timestamp") or datetime.now().isoformat()
    full_json = json.dumps(analysis_data)
    summary_json = json.dumps(summary)
    
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO analysis_history (
                    analysis_id, product_name, product_url, platform, brand, image_url,
                    product_rating, total_reviews, genuine_count, fake_count, suspicious_count,
                    genuine_percentage, fake_percentage, suspicious_percentage,
                    review_trust_score, review_trust_category, model_name,
                    summary_json, full_data_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(analysis_id) DO UPDATE SET
                    product_name=excluded.product_name,
                    product_url=excluded.product_url,
                    platform=excluded.platform,
                    brand=excluded.brand,
                    image_url=excluded.image_url,
                    product_rating=excluded.product_rating,
                    total_reviews=excluded.total_reviews,
                    genuine_count=excluded.genuine_count,
                    fake_count=excluded.fake_count,
                    suspicious_count=excluded.suspicious_count,
                    genuine_percentage=excluded.genuine_percentage,
                    fake_percentage=excluded.fake_percentage,
                    suspicious_percentage=excluded.suspicious_percentage,
                    review_trust_score=excluded.review_trust_score,
                    review_trust_category=excluded.review_trust_category,
                    model_name=excluded.model_name,
                    summary_json=excluded.summary_json,
                    full_data_json=excluded.full_data_json,
                    created_at=excluded.created_at
            """, (
                analysis_id, product_name, product_url, platform, brand, image_url,
                product_rating, total, genuine, fake, suspicious,
                gen_pct, fake_pct, sus_pct,
                trust_score, trust_cat, model_name,
                summary_json, full_json, created_at
            ))
            conn.commit()
    except Exception as e:
        logger.warning("Could not persist analysis record to SQLite: %s", e)
    return analysis_id

def get_analysis_record(analysis_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves full analysis payload by analysis ID from SQLite."""
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT full_data_json FROM analysis_history WHERE analysis_id = ?", (analysis_id,))
            row = cursor.fetchone()
            if row and row["full_data_json"]:
                return json.loads(row["full_data_json"])
    except Exception as e:
        logger.warning("Error reading from SQLite: %s", e)
    return None

def find_cached_product_metadata(product_id: str, platform_keyword: str = "amazon") -> Optional[Dict[str, Any]]:
    """
    Looks up previously fetched non-generic metadata for the same product identifier
    (e.g., Amazon ASIN) in the local analysis_history table. Used only as a metadata
    cache when a store temporarily returns a bot-check page for a previously scanned item.
    """
    if not product_id or len(product_id.strip()) < 6:
        return None
    pid = product_id.strip()
    try:
        from app.extractors.media_resolver import is_generic_product_title
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT product_name, product_url, brand, image_url, product_rating, total_reviews
                FROM analysis_history
                WHERE LOWER(platform) LIKE ? AND UPPER(product_url) LIKE ?
                ORDER BY created_at DESC
                LIMIT 10
                """,
                (f"%{platform_keyword.lower()}%", f"%{pid.upper()}%"),
            )
            for row in cursor.fetchall():
                name = row["product_name"] or ""
                if not is_generic_product_title(name):
                    return {
                        "product_name": name,
                        "product_url": row["product_url"] or "",
                        "brand": row["brand"] or "",
                        "image_url": row["image_url"] or "",
                        "product_rating": row["product_rating"],
                        "total_reviews_count": row["total_reviews"] or 0,
                    }
    except Exception as e:
        logger.debug("Cached metadata lookup skipped: %s", e)
    return None


def list_recent_analyses(limit: int = 30) -> List[Dict[str, Any]]:
    """Lists summary cards of recent analyses for the history page."""
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT 
                    analysis_id, product_name, product_url, platform, brand, image_url,
                    product_rating, total_reviews, genuine_count, fake_count, suspicious_count,
                    genuine_percentage, fake_percentage, suspicious_percentage,
                    review_trust_score, review_trust_category, model_name, created_at
                FROM analysis_history
                ORDER BY created_at DESC
                LIMIT ?
            """, (limit,))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
    except Exception as e:
        logger.warning("Error listing analyses from SQLite: %s", e)
        return []

def delete_analysis_record(analysis_id: str) -> bool:
    """Deletes an analysis report by ID."""
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM analysis_history WHERE analysis_id = ?", (analysis_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception:
        return False

def clear_all_history() -> int:
    """Clears all records in analysis_history."""
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM analysis_history")
            conn.commit()
            return cursor.rowcount
    except Exception:
        return 0

# Initialize on import
init_db()
