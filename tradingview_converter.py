#!/usr/bin/env python3
"""삼성증권 해외주식 매매체결현황(CSV) -> TradingView 임포트용 CSV 변환기.

사용법:
    python3 tradingview_converter.py <입력.csv> [-o 출력디렉터리]

생성물:
    tradingview_transactions.csv  거래내역 (Symbol/Date/Type/Quantity/Price/Commission/Currency)
    tradingview_watchlist.txt     종목 심볼 목록 (TradingView 관심종목 임포트용)
"""

import argparse
import csv
import io
import os
import sys

# 증권사 한글 종목명 -> TradingView 심볼(EXCHANGE:TICKER)
# TradingView는 NYSE Arca 상장 ETF를 AMEX 접두사로 표기한다.
NAME_TO_SYMBOL = {
    "iShares 0-3 Month 미국 국고채 ETF": "AMEX:SGOV",
    "Schwab 미국 배당주 ETF": "AMEX:SCHD",
    "ProShares QQQ 2배 ETF": "AMEX:QLD",
    "아이온큐": "NYSE:IONQ",
    "알파벳 Class A": "NASDAQ:GOOGL",
}

# 주문구분 접미사 -> TradingView 거래유형
SIDE_SUFFIX = {"매수": "Buy", "매도": "Sell"}

HEADER_FIRST_CELL = "매매일자"
SUMMARY_MARK = "▣"


def read_rows(path):
    """CP949(EUC-KR) 또는 UTF-8로 저장된 증권사 CSV를 읽어 행 리스트로 반환."""
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit(f"인코딩을 판별할 수 없습니다: {path}")
    return list(csv.reader(io.StringIO(text)))


def parse_trades(rows):
    """머리말/합계행을 걸러내고 체결 단위 거래만 추출."""
    trades = []
    unknown = set()
    header_seen = False
    for row in rows:
        if not row:
            continue
        first = row[0].strip()
        if first.startswith(HEADER_FIRST_CELL):
            header_seen = True
            continue
        if not header_seen or len(row) < 10:
            continue
        if not first or SUMMARY_MARK in row[3]:  # 매수합/매도합 등 합계행
            continue

        name = row[2].strip()
        order = row[3].strip()
        side = next((v for k, v in SIDE_SUFFIX.items() if order.endswith(k)), None)
        if side is None:
            continue

        symbol = NAME_TO_SYMBOL.get(name)
        if symbol is None:
            unknown.add(name)
            symbol = name  # 심볼을 모르면 원본 종목명을 남겨 수동 수정하도록 한다

        trades.append(
            {
                "Symbol": symbol,
                "Date": first.replace("/", "-"),
                "Type": side,
                "Quantity": row[4].strip(),
                "Price": row[5].strip(),
                "Commission": row[7].strip(),
                "Currency": row[9].strip(),
                "Note": f"{name} / 결제일 {row[1].strip().replace('/', '-')}",
            }
        )
    return trades, unknown


def write_outputs(trades, outdir):
    os.makedirs(outdir, exist_ok=True)
    fields = ["Symbol", "Date", "Type", "Quantity", "Price", "Commission", "Currency", "Note"]

    tx_path = os.path.join(outdir, "tradingview_transactions.csv")
    with open(tx_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(trades)

    wl_path = os.path.join(outdir, "tradingview_watchlist.txt")
    seen, symbols = set(), []
    for t in trades:
        if t["Symbol"] not in seen:
            seen.add(t["Symbol"])
            symbols.append(t["Symbol"])
    with open(wl_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(symbols) + "\n")

    return tx_path, wl_path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="증권사 매매체결현황 CSV 경로")
    ap.add_argument("-o", "--outdir", default=".", help="출력 디렉터리 (기본: 현재 경로)")
    args = ap.parse_args(argv)

    trades, unknown = parse_trades(read_rows(args.input))
    if not trades:
        raise SystemExit("변환할 체결 내역을 찾지 못했습니다.")

    tx_path, wl_path = write_outputs(trades, args.outdir)
    print(f"체결 {len(trades)}건 변환 완료")
    print(f"  {tx_path}")
    print(f"  {wl_path}")
    if unknown:
        print("심볼 매핑이 없는 종목(원본 종목명 그대로 기록됨):", file=sys.stderr)
        for name in sorted(unknown):
            print(f"  - {name}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
