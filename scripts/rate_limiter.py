"""Dynamic Upbit API Rate Limiter with Remaining-Req header parsing, 429 backoff, and 418 halt."""

import re
import time
import threading
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple
import requests

from config import (
    DEFAULT_RPS_BY_GROUP,
    MAX_RETRIES,
    BASE_BACKOFF_SEC,
    MAX_BACKOFF_SEC,
    REQUEST_TIMEOUT_SEC,
)

REMAINING_REQ_PATTERN = re.compile(
    r"group=([^;\s]+);\s*min=(\d+);\s*sec=(\d+)"
)


class UpbitBanError(RuntimeError):
    """Raised when HTTP 418 IP/account temporary ban is detected."""
    def __init__(self, message: str, unblock_epoch: Optional[float] = None):
        super().__init__(message)
        self.unblock_epoch = unblock_epoch


class DynamicRateLimiter:
    """Thread-safe per-group dynamic rate limiter synchronized with Upbit Remaining-Req headers."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}
        self._min_interval: Dict[str, float] = {
            k: 1.0 / v for k, v in DEFAULT_RPS_BY_GROUP.items()
        }
        self._ban_until: float = 0.0
        self.stats = {
            "total_calls": 0,
            "success_calls": 0,
            "retry_count": 0,
            "http_429_count": 0,
            "http_418_count": 0,
            "error_count": 0,
            "errors": [],
        }

    def _record_error(self, group: str, url: str, status: Optional[int], msg: str):
        with self._lock:
            self.stats["error_count"] += 1
            if len(self.stats["errors"]) < 200:
                self.stats["errors"].append({
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "group": group,
                    "url": url,
                    "status": status,
                    "message": msg[:300],
                })

    def wait_slot(self, group: str):
        while True:
            with self._lock:
                now = time.monotonic()
                if self._ban_until > time.time():
                    wait_ban = self._ban_until - time.time()
                    raise UpbitBanError(
                        f"HTTP 418 active ban. Blocked for {wait_ban:.1f}s.",
                        unblock_epoch=self._ban_until,
                    )
                interval = self._min_interval.get(group, self._min_interval["default"])
                target = self._next_allowed.get(group, now)
                if now >= target:
                    self._next_allowed[group] = now + interval
                    return
                sleep_for = target - now
            if sleep_for > 0:
                time.sleep(min(sleep_for, 1.0))

    def update_from_headers(self, group: str, headers: Dict[str, str]):
        raw = headers.get("Remaining-Req") or headers.get("remaining-req")
        if not raw:
            return
        m = REMAINING_REQ_PATTERN.search(raw)
        if not m:
            return
        hdr_group, rem_min, rem_sec = m.group(1), int(m.group(2)), int(m.group(3))
        target_group = hdr_group or group
        with self._lock:
            base_rps = DEFAULT_RPS_BY_GROUP.get(target_group, DEFAULT_RPS_BY_GROUP["default"])
            base_interval = 1.0 / base_rps
            if rem_sec <= 1:
                self._min_interval[target_group] = max(base_interval * 2.5, 0.35)
                self._next_allowed[target_group] = max(
                    self._next_allowed.get(target_group, 0.0),
                    time.monotonic() + 0.5,
                )
            elif rem_sec <= 3:
                self._min_interval[target_group] = max(base_interval * 1.4, 0.18)
            else:
                self._min_interval[target_group] = base_interval

    def parse_418_unblock_time(self, response: requests.Response) -> float:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                return time.time() + float(retry_after)
            except ValueError:
                pass
        text = response.text or ""
        m = re.search(r"(\d+)\s*초", text)
        if m:
            return time.time() + float(m.group(1))
        return time.time() + 60.0

    def get_json(
        self,
        session: requests.Session,
        url: str,
        params: Optional[dict] = None,
        group: str = "default",
    ) -> Tuple[Optional[object], Optional[str]]:
        """Execute GET request with dynamic throttling, bounded 429 retries, and 418 halt."""
        last_err = None
        for attempt in range(MAX_RETRIES + 1):
            self.wait_slot(group)
            with self._lock:
                self.stats["total_calls"] += 1
            try:
                resp = session.get(url, params=params, timeout=REQUEST_TIMEOUT_SEC)
                self.update_from_headers(group, resp.headers)

                if resp.status_code == 200:
                    with self._lock:
                        self.stats["success_calls"] += 1
                    return resp.json(), None

                if resp.status_code == 418:
                    unblock_epoch = self.parse_418_unblock_time(resp)
                    with self._lock:
                        self.stats["http_418_count"] += 1
                        self._ban_until = max(self._ban_until, unblock_epoch)
                    err_msg = (
                        "HTTP 418 ban detected; halting requests until "
                        f"{datetime.fromtimestamp(unblock_epoch, timezone.utc).isoformat()}"
                    )
                    self._record_error(group, url, 418, err_msg)
                    raise UpbitBanError(err_msg, unblock_epoch=unblock_epoch)

                if resp.status_code == 429:
                    with self._lock:
                        self.stats["http_429_count"] += 1
                    if attempt < MAX_RETRIES:
                        with self._lock:
                            self.stats["retry_count"] += 1
                        retry_after = resp.headers.get("Retry-After")
                        if retry_after:
                            try:
                                delay = min(float(retry_after), MAX_BACKOFF_SEC)
                            except ValueError:
                                delay = min(BASE_BACKOFF_SEC * (2 ** attempt), MAX_BACKOFF_SEC)
                        else:
                            delay = min(BASE_BACKOFF_SEC * (2 ** attempt), MAX_BACKOFF_SEC)
                        time.sleep(delay)
                        continue
                    last_err = f"HTTP 429 exceeded max retries ({MAX_RETRIES})"
                    self._record_error(group, url, 429, last_err)
                    return None, last_err

                if 500 <= resp.status_code < 600 and attempt < MAX_RETRIES:
                    with self._lock:
                        self.stats["retry_count"] += 1
                    delay = min(BASE_BACKOFF_SEC * (2 ** attempt), MAX_BACKOFF_SEC)
                    time.sleep(delay)
                    continue

                last_err = f"HTTP {resp.status_code}: {(resp.text or '')[:180]}"
                self._record_error(group, url, resp.status_code, last_err)
                return None, last_err

            except UpbitBanError:
                raise
            except requests.RequestException as exc:
                last_err = f"RequestException: {exc}"
                if attempt < MAX_RETRIES:
                    with self._lock:
                        self.stats["retry_count"] += 1
                    delay = min(BASE_BACKOFF_SEC * (2 ** attempt), MAX_BACKOFF_SEC)
                    time.sleep(delay)
                    continue
                self._record_error(group, url, None, last_err)
                return None, last_err

        return None, last_err or "unknown_error"
