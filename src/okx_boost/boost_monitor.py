from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


BOOST_URL = "https://web3.okx.com/zh-hans/boost"
BOOST_TOKEN_URL = "https://web3.okx.com/token?ct=boost&page={page}"

CHAIN_ID_MAP = {
    1: "ethereum",
    10: "optimism",
    56: "bsc",
    137: "polygon",
    196: "xlayer",
    250: "fantom",
    324: "zksync",
    8453: "base",
    42161: "arbitrum",
    43114: "avalanche",
    501: "solana",
}


@dataclass
class TokenCandidate:
    symbol: str
    chain: str
    address: str
    bonus_percent: int
    source_url: str


def _contains_boost_hint(url: str) -> bool:
    u = url.lower()
    return any(x in u for x in ["boost", "x-launch", "x-campaign", "ranking", "ct=boost"])


def _normalize_chain(chain_value: Any) -> str:
    if chain_value is None:
        return "unknown"
    if isinstance(chain_value, int):
        return CHAIN_ID_MAP.get(chain_value, str(chain_value))
    text = str(chain_value).strip().lower()
    if text.isdigit():
        return CHAIN_ID_MAP.get(int(text), text)
    return text


def _extract_bonus_from_tags(tags: Any) -> int:
    if not isinstance(tags, list):
        return 0
    for tag in tags:
        if not isinstance(tag, dict):
            continue
        key = str(tag.get("k", "")).lower()
        if key != "dexboost":
            continue
        extra = tag.get("e") or {}
        if isinstance(extra, dict):
            icon_text = extra.get("iconText") or extra.get("icontext")
            if icon_text is not None:
                return _parse_bonus(icon_text)
    return 0


def _find_tokens_from_ranking_payload(payload: Any, source_url: str) -> list[TokenCandidate]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        return []

    items = data.get("marketListsTokenInfos")
    if not isinstance(items, list):
        return []

    out: list[TokenCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        symbol = item.get("smbl") or item.get("symbol") or item.get("token")
        address = item.get("ca") or item.get("address") or item.get("contractAddress")
        if not symbol or not address or not _looks_like_address(str(address)):
            continue

        chain = _normalize_chain(item.get("chain"))
        bonus_percent = _extract_bonus_from_tags(item.get("t"))
        out.append(
            TokenCandidate(
                symbol=str(symbol).upper(),
                chain=chain,
                address=str(address),
                bonus_percent=bonus_percent,
                source_url=source_url,
            )
        )
    return out


def _find_tokens_generic(payload: Any, source_url: str) -> list[TokenCandidate]:
    out: list[TokenCandidate] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            lowered = {str(k).lower(): v for k, v in node.items()}

            symbol = (
                lowered.get("smbl")
                or lowered.get("symbol")
                or lowered.get("token")
                or lowered.get("ticker")
            )
            address = (
                lowered.get("ca")
                or lowered.get("address")
                or lowered.get("tokenaddress")
                or lowered.get("contract")
                or lowered.get("contractaddress")
                or lowered.get("mint")
            )
            chain = _normalize_chain(
                lowered.get("chain") or lowered.get("chainname") or lowered.get("network")
            )

            bonus_raw = (
                lowered.get("bonus")
                or lowered.get("bonuspercent")
                or lowered.get("extrabonus")
                or lowered.get("volumebonus")
                or lowered.get("rewardmultiplier")
            )
            bonus_percent = _parse_bonus(bonus_raw)
            if bonus_percent == 0:
                bonus_percent = _extract_bonus_from_tags(lowered.get("t"))

            if symbol and address and _looks_like_address(str(address)):
                out.append(
                    TokenCandidate(
                        symbol=str(symbol).upper(),
                        chain=chain,
                        address=str(address),
                        bonus_percent=bonus_percent,
                        source_url=source_url,
                    )
                )

            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return out


def _looks_like_address(value: str) -> bool:
    if value.startswith("0x") and len(value) == 42:
        return True
    # Solana base58-ish quick check
    if 32 <= len(value) <= 44 and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]+", value):
        return True
    return False


def _parse_bonus(raw: Any) -> int:
    if raw is None:
        return 0
    if isinstance(raw, (int, float)):
        # if API gives 0.5 as ratio, convert to 50
        if 0 < raw < 2:
            return int(raw * 100)
        return int(raw)
    text = str(raw)
    m = re.search(r"(\d{1,3})", text)
    return int(m.group(1)) if m else 0


def _load_seen(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return set()
    if not isinstance(obj, list):
        return set()
    return {str(x) for x in obj}


def _save_seen(path: Path, seen: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(seen), ensure_ascii=False, indent=2), encoding="utf-8")


def run_monitor(
    user_data_dir: Path,
    output_dir: Path,
    headless: bool,
    timeout_ms: int,
    channel: str | None,
    start_page: int,
    end_page: int,
) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    seen_path = output_dir / "seen_tokens.json"
    seen = _load_seen(seen_path)

    captured_endpoints: dict[str, dict[str, Any]] = {}
    token_hits: list[TokenCandidate] = []

    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(user_data_dir),
            "headless": headless,
        }
        if channel:
            launch_kwargs["channel"] = channel

        try:
            context = p.chromium.launch_persistent_context(**launch_kwargs)
        except PlaywrightError as e:
            msg = str(e)
            if "libnspr4.so" in msg or "error while loading shared libraries" in msg:
                raise SystemExit(
                    "Playwright browser runtime dependency missing (libnspr4).\n"
                    "Fix on Ubuntu/WSL:\n"
                    "  sudo apt-get update && sudo apt-get install -y libnspr4 libnss3\n"
                    "Then rerun: uv run okx-boost-monitor --headless\n"
                    "Alternative: use system Chrome channel:\n"
                    "  uv run okx-boost-monitor --channel chrome --headless"
                )
            raise

        page = context.new_page()

        def on_response(resp) -> None:
            url = resp.url
            if not _contains_boost_hint(url):
                return
            ctype = (resp.headers or {}).get("content-type", "")
            if "json" not in ctype.lower():
                return

            meta = {
                "status": resp.status,
                "content_type": ctype,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
            captured_endpoints[url] = meta

            try:
                payload = resp.json()
            except Exception:
                return

            tokens = _find_tokens_from_ranking_payload(payload, url)
            if not tokens:
                tokens = _find_tokens_generic(payload, url)
            token_hits.extend(tokens)

        page.on("response", on_response)

        # Keep old boost home for discovery
        page.goto(BOOST_URL, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            pass
        page.wait_for_timeout(1500)

        for page_no in range(start_page, end_page + 1):
            page.goto(BOOST_TOKEN_URL.format(page=page_no), wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=timeout_ms)
            except PlaywrightTimeoutError:
                pass
            # Give some time for lazy requests
            page.wait_for_timeout(2500)

        context.close()

    # Deduplicate by (symbol,chain,address)
    dedup: dict[tuple[str, str, str], TokenCandidate] = {}
    for t in token_hits:
        key = (t.symbol, t.chain, t.address)
        if key not in dedup or t.bonus_percent > dedup[key].bonus_percent:
            dedup[key] = t

    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    endpoints_file = output_dir / f"captured_endpoints_{now}.json"
    endpoints_file.write_text(
        json.dumps(captured_endpoints, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    tokens_file = output_dir / f"captured_tokens_{now}.json"
    token_rows = [t.__dict__ for t in dedup.values()]
    token_rows.sort(key=lambda x: (-int(x.get("bonus_percent", 0)), x["symbol"], x["chain"]))
    tokens_file.write_text(json.dumps(token_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    current_keys = {f"{t.chain}:{t.address}" for t in dedup.values()}
    new_keys_set = set(current_keys - seen)

    new_rows = [
        t.__dict__
        for t in dedup.values()
        if f"{t.chain}:{t.address}" in new_keys_set
    ]
    new_rows.sort(key=lambda x: (-int(x.get("bonus_percent", 0)), x["symbol"], x["chain"]))

    new_file = output_dir / f"new_tokens_{now}.json"
    new_file.write_text(json.dumps(new_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    _save_seen(seen_path, seen | current_keys)

    print(f"Captured endpoints: {len(captured_endpoints)} -> {endpoints_file}")
    print(f"Captured tokens: {len(dedup)} -> {tokens_file}")
    print(f"New tokens: {len(new_rows)} -> {new_file}")
    if token_rows:
        bonus_hist: dict[int, int] = {}
        for row in token_rows:
            b = int(row.get("bonus_percent", 0))
            bonus_hist[b] = bonus_hist.get(b, 0) + 1
        print("Bonus distribution:", ", ".join(f"{k}%={v}" for k, v in sorted(bonus_hist.items(), reverse=True)))
    if new_rows:
        print("New token symbols:", ", ".join(sorted({r['symbol'] for r in new_rows})))

    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitor OKX Boost ranking related network requests")
    parser.add_argument(
        "--user-data-dir",
        default=".playwright_okx_profile",
        help="Persistent Chromium profile dir (keeps login session)",
    )
    parser.add_argument("--output-dir", default="data/boost_monitor", help="Output directory")
    parser.add_argument("--headless", action="store_true", help="Run headless")
    parser.add_argument(
        "--channel",
        default=None,
        help="Optional browser channel, e.g. chrome or msedge (uses system browser)",
    )
    parser.add_argument("--timeout-ms", type=int, default=45000)
    parser.add_argument("--start-page", type=int, default=1, help="Start page for /token?ct=boost")
    parser.add_argument("--end-page", type=int, default=3, help="End page for /token?ct=boost")
    args = parser.parse_args()

    if args.start_page <= 0 or args.end_page <= 0 or args.start_page > args.end_page:
        raise SystemExit("Invalid page range: require 1 <= start-page <= end-page")

    root = Path(__file__).resolve().parents[2]
    exit_code = run_monitor(
        user_data_dir=(root / args.user_data_dir),
        output_dir=(root / args.output_dir),
        headless=args.headless,
        timeout_ms=args.timeout_ms,
        channel=args.channel,
        start_page=args.start_page,
        end_page=args.end_page,
    )
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
