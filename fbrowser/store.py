"""SQLite persistence for groups, proxies, profiles and app settings."""

import json
import secrets
import sqlite3
import string
import threading
import time
from typing import Any, Dict, Iterable, List, Optional

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    remark TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS proxies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT 'http',
    host TEXT NOT NULL,
    port INTEGER NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    password TEXT NOT NULL DEFAULT '',
    remark TEXT NOT NULL DEFAULT '',
    check_json TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    seq INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    group_id INTEGER,
    remark TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    proxy_json TEXT NOT NULL DEFAULT '{}',
    settings_json TEXT NOT NULL DEFAULT '{}',
    fingerprint_json TEXT NOT NULL DEFAULT '{}',
    pending_cookies_json TEXT,
    last_config_json TEXT,
    last_ip TEXT,
    last_geo_json TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_opened_at REAL,
    last_closed_at REAL
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    user_agent TEXT NOT NULL DEFAULT '',
    exclude TEXT NOT NULL DEFAULT '',
    interval_hours INTEGER NOT NULL DEFAULT 24,
    userinfo_json TEXT,
    last_error TEXT NOT NULL DEFAULT '',
    updated_at REAL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_JSON_COLUMNS = {
    "tags_json": "tags",
    "proxy_json": "proxy",
    "settings_json": "settings",
    "fingerprint_json": "fingerprint",
    "pending_cookies_json": "pending_cookies",
    "last_config_json": "last_config",
    "last_geo_json": "last_geo",
    "check_json": "check",
    "outbound_json": "outbound",
    "userinfo_json": "userinfo",
}

# Columns added after the first release: (table, column, definition).
_MIGRATIONS = (
    ("proxies", "outbound_json", "TEXT"),
    ("proxies", "subscription_id", "INTEGER"),
    ("proxies", "position", "INTEGER NOT NULL DEFAULT 0"),
)


def _dumps(value: Any) -> Optional[str]:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    out: Dict[str, Any] = {}
    for key in row.keys():
        value = row[key]
        if key in _JSON_COLUMNS:
            out[_JSON_COLUMNS[key]] = json.loads(value) if value else None
        else:
            out[key] = value
    return out


def new_profile_id() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "k" + "".join(secrets.choice(alphabet) for _ in range(7))


class Store:
    def __init__(self, path: Optional[str] = None):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path or paths.db_path()), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(SCHEMA)
        for table, column, definition in _MIGRATIONS:
            have = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
            if column not in have:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        self._db.execute("CREATE INDEX IF NOT EXISTS proxies_sub ON proxies(subscription_id, position)")
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _exec(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._db.execute(sql, tuple(args))
            self._db.commit()
            return cur

    def _all(self, sql: str, args: Iterable[Any] = ()) -> List[Dict[str, Any]]:
        with self._lock:
            return [_row(r) for r in self._db.execute(sql, tuple(args)).fetchall()]  # type: ignore[misc]

    def _one(self, sql: str, args: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
        with self._lock:
            return _row(self._db.execute(sql, tuple(args)).fetchone())

    # ---------------------------------------------------------------- settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self._exec(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    # ------------------------------------------------------------------ groups
    def list_groups(self) -> List[Dict[str, Any]]:
        return self._all(
            "SELECT g.*, (SELECT COUNT(*) FROM profiles p WHERE p.group_id=g.id) AS profile_count "
            "FROM groups g ORDER BY g.id"
        )

    def get_group(self, group_id: int) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM groups WHERE id=?", (group_id,))

    def create_group(self, name: str, remark: str = "") -> Dict[str, Any]:
        cur = self._exec(
            "INSERT INTO groups(name, remark, created_at) VALUES(?, ?, ?)", (name, remark, time.time())
        )
        return self.get_group(cur.lastrowid)  # type: ignore[arg-type,return-value]

    def update_group(self, group_id: int, name: str, remark: str) -> Optional[Dict[str, Any]]:
        self._exec("UPDATE groups SET name=?, remark=? WHERE id=?", (name, remark, group_id))
        return self.get_group(group_id)

    def delete_group(self, group_id: int) -> None:
        with self._lock:
            self._db.execute("UPDATE profiles SET group_id=NULL WHERE group_id=?", (group_id,))
            self._db.execute("DELETE FROM groups WHERE id=?", (group_id,))
            self._db.commit()

    # ----------------------------------------------------------------- proxies
    _PROFILES_USING = (
        "(SELECT COUNT(*) FROM profiles p WHERE json_extract(p.proxy_json, '$.mode')='saved' "
        "AND json_extract(p.proxy_json, '$.proxy_id')=x.id)"
    )

    def list_proxies(self) -> List[Dict[str, Any]]:
        return self._all(
            f"SELECT x.*, {self._PROFILES_USING} AS profile_count, s.name AS subscription_name "
            "FROM proxies x LEFT JOIN subscriptions s ON s.id=x.subscription_id "
            "ORDER BY x.subscription_id IS NOT NULL, x.subscription_id, x.position, x.id"
        )

    def get_proxy(self, proxy_id: int) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM proxies WHERE id=?", (proxy_id,))

    def get_proxies(self, ids: List[int]) -> List[Dict[str, Any]]:
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        return self._all(f"SELECT * FROM proxies WHERE id IN ({marks}) ORDER BY id", ids)

    @staticmethod
    def _proxy_values(data: Dict[str, Any]) -> tuple:
        return (
            data.get("name", ""),
            data.get("type", "http"),
            data["host"],
            int(data["port"]),
            data.get("username", ""),
            data.get("password", ""),
            data.get("remark", ""),
            _dumps(data.get("outbound")),
        )

    def create_proxy(self, data: Dict[str, Any], subscription_id: Optional[int] = None, position: int = 0) -> Dict[str, Any]:
        cur = self._exec(
            "INSERT INTO proxies(name, type, host, port, username, password, remark, outbound_json, "
            "subscription_id, position, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*self._proxy_values(data), subscription_id, position, time.time()),
        )
        return self.get_proxy(cur.lastrowid)  # type: ignore[arg-type,return-value]

    def update_proxy(self, proxy_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        old = self.get_proxy(proxy_id) or {}
        moved = any(old.get(k) != data.get(k) for k in ("type", "host", "port", "outbound"))
        self._exec(
            "UPDATE proxies SET name=?, type=?, host=?, port=?, username=?, password=?, remark=?, outbound_json=?"
            + (", check_json=NULL" if moved else "") + " WHERE id=?",
            (*self._proxy_values(data), proxy_id),
        )
        return self.get_proxy(proxy_id)

    def set_proxy_check(self, proxy_id: int, check: Dict[str, Any]) -> None:
        self._exec("UPDATE proxies SET check_json=? WHERE id=?", (_dumps(check), proxy_id))

    def delete_proxy(self, proxy_id: int) -> None:
        self._exec("DELETE FROM proxies WHERE id=?", (proxy_id,))

    # ----------------------------------------------------------- subscriptions
    def list_subscriptions(self) -> List[Dict[str, Any]]:
        return self._all(
            "SELECT s.*, (SELECT COUNT(*) FROM proxies x WHERE x.subscription_id=s.id) AS node_count, "
            f"(SELECT COALESCE(SUM({self._PROFILES_USING}), 0) FROM proxies x WHERE x.subscription_id=s.id) "
            "AS profile_count FROM subscriptions s ORDER BY s.id"
        )

    def get_subscription(self, sub_id: int) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM subscriptions WHERE id=?", (sub_id,))

    def create_subscription(self, data: Dict[str, Any]) -> Dict[str, Any]:
        cur = self._exec(
            "INSERT INTO subscriptions(name, url, user_agent, exclude, interval_hours, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (data.get("name", ""), data["url"], data.get("user_agent", ""), data.get("exclude", ""),
             int(data.get("interval_hours", 24)), time.time()),
        )
        return self.get_subscription(cur.lastrowid)  # type: ignore[arg-type,return-value]

    def update_subscription(self, sub_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        self._exec(
            "UPDATE subscriptions SET name=?, url=?, user_agent=?, exclude=?, interval_hours=? WHERE id=?",
            (data.get("name", ""), data["url"], data.get("user_agent", ""), data.get("exclude", ""),
             int(data.get("interval_hours", 24)), sub_id),
        )
        return self.get_subscription(sub_id)

    def set_subscription_state(self, sub_id: int, **fields: Any) -> None:
        cols = {"userinfo": "userinfo_json", "last_error": "last_error", "updated_at": "updated_at", "name": "name"}
        sets = [f"{cols[k]}=?" for k in fields]
        values = [_dumps(v) if k == "userinfo" else v for k, v in fields.items()]
        self._exec(f"UPDATE subscriptions SET {', '.join(sets)} WHERE id=?", (*values, sub_id))

    def delete_subscription(self, sub_id: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM proxies WHERE subscription_id=?", (sub_id,))
            self._db.execute("DELETE FROM subscriptions WHERE id=?", (sub_id,))
            self._db.commit()

    def sync_subscription(self, sub_id: int, nodes: List[Dict[str, Any]]) -> Dict[str, int]:
        """Make the subscription's proxies match `nodes`. A node that is still
        there (same name, else same protocol + address) keeps its id, so the
        environments using it keep working."""
        with self._lock:
            existing = [_row(r) for r in self._db.execute(
                "SELECT * FROM proxies WHERE subscription_id=? ORDER BY position, id", (sub_id,))]
            by_name: Dict[str, List[Dict[str, Any]]] = {}
            by_addr: Dict[tuple, List[Dict[str, Any]]] = {}
            for row in existing:
                by_name.setdefault(row["name"], []).append(row)  # type: ignore[index]
                by_addr.setdefault((row["type"], row["host"], row["port"]), []).append(row)  # type: ignore[index]
            used: set = set()
            added = updated = 0
            now = time.time()
            for position, node in enumerate(nodes):
                match = next((r for r in by_name.get(node["name"], []) if r["id"] not in used), None) or next(
                    (r for r in by_addr.get((node["type"], node["host"], node["port"]), []) if r["id"] not in used),
                    None)
                values = self._proxy_values(node)
                if match:
                    used.add(match["id"])
                    moved = any(match.get(k) != node.get(k) for k in ("type", "host", "port", "outbound"))
                    self._db.execute(
                        "UPDATE proxies SET name=?, type=?, host=?, port=?, username=?, password=?, remark=?, "
                        "outbound_json=?, position=?" + (", check_json=NULL" if moved else "") + " WHERE id=?",
                        (*values[:6], match.get("remark", ""), values[7], position, match["id"]),
                    )
                    updated += 1
                else:
                    self._db.execute(
                        "INSERT INTO proxies(name, type, host, port, username, password, remark, outbound_json, "
                        "subscription_id, position, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (*values, sub_id, position, now),
                    )
                    added += 1
            gone = [r["id"] for r in existing if r["id"] not in used]  # type: ignore[index]
            affected = 0
            for proxy_id in gone:
                affected += self._db.execute(
                    "SELECT COUNT(*) FROM profiles WHERE json_extract(proxy_json, '$.mode')='saved' "
                    "AND json_extract(proxy_json, '$.proxy_id')=?", (proxy_id,)).fetchone()[0]
                self._db.execute("DELETE FROM proxies WHERE id=?", (proxy_id,))
            self._db.commit()
        return {"added": added, "updated": updated, "removed": len(gone), "affected_profiles": affected}

    # ---------------------------------------------------------------- profiles
    def _next_seq(self) -> int:
        row = self._one("SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM profiles")
        return int(row["n"]) if row else 1

    def list_profiles(
        self,
        group_id: Optional[int] = None,
        keyword: str = "",
        ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM profiles WHERE 1=1"
        args: List[Any] = []
        if group_id is not None:
            if group_id == 0:
                sql += " AND group_id IS NULL"
            else:
                sql += " AND group_id=?"
                args.append(group_id)
        if keyword:
            sql += " AND (name LIKE ? OR remark LIKE ? OR id LIKE ? OR CAST(seq AS TEXT)=? OR tags_json LIKE ?)"
            like = f"%{keyword}%"
            args += [like, like, like, keyword, like]
        if ids is not None:
            if not ids:
                return []
            sql += f" AND id IN ({','.join('?' * len(ids))})"
            args += ids
        sql += " ORDER BY seq DESC"
        return self._all(sql, args)

    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM profiles WHERE id=?", (profile_id,))

    def create_profile(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            profile_id = new_profile_id()
            while self.get_profile(profile_id):
                profile_id = new_profile_id()
            seq = self._next_seq()
            self._db.execute(
                "INSERT INTO profiles(id, seq, name, group_id, remark, tags_json, proxy_json, settings_json, "
                "fingerprint_json, pending_cookies_json, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    seq,
                    data.get("name") or f"环境 {seq}",
                    data.get("group_id"),
                    data.get("remark", ""),
                    _dumps(data.get("tags") or []),
                    _dumps(data.get("proxy") or {"mode": "none"}),
                    _dumps(data.get("settings") or {}),
                    _dumps(data.get("fingerprint") or {}),
                    _dumps(data.get("pending_cookies")),
                    now,
                    now,
                ),
            )
            self._db.commit()
        return self.get_profile(profile_id)  # type: ignore[return-value]

    _PATCHABLE = {
        "name": "name",
        "group_id": "group_id",
        "remark": "remark",
        "tags": "tags_json",
        "proxy": "proxy_json",
        "settings": "settings_json",
        "fingerprint": "fingerprint_json",
        "pending_cookies": "pending_cookies_json",
        "last_config": "last_config_json",
        "last_ip": "last_ip",
        "last_geo": "last_geo_json",
        "last_opened_at": "last_opened_at",
        "last_closed_at": "last_closed_at",
    }

    def update_profile(self, profile_id: str, fields: Dict[str, Any], touch: bool = True) -> Optional[Dict[str, Any]]:
        sets, args = [], []
        for key, value in fields.items():
            column = self._PATCHABLE.get(key)
            if not column:
                continue
            sets.append(f"{column}=?")
            args.append(_dumps(value) if column.endswith("_json") else value)
        if touch:
            sets.append("updated_at=?")
            args.append(time.time())
        if sets:
            args.append(profile_id)
            self._exec(f"UPDATE profiles SET {', '.join(sets)} WHERE id=?", args)
        return self.get_profile(profile_id)

    def delete_profile(self, profile_id: str) -> None:
        self._exec("DELETE FROM profiles WHERE id=?", (profile_id,))
