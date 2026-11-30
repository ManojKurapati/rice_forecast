"""Command line:  python -m rice_intel update | report | status"""
import argparse
import sys
from datetime import date

from . import store
from .config import DATA_DIR, HOME_MARKET


def update(args):
    from .sources import comtrade, tradestat, worldbank
    errors = []
    if not args.skip_india:
        n, errs = tradestat.update()
        errors += errs
    if not args.skip_vietnam:
        try:
            comtrade.update_vietnam_mirror()
            comtrade.update_annual()
        except Exception as e:
            errors.append(f"Comtrade: {e}")
    try:
        worldbank.update()
    except Exception as e:
        errors.append(f"World Bank prices: {e} (set WORLD_BANK_CMO_URL to the current link)")
    print(store.freshness().to_string(index=False))
    if errors:
        print(f"\n{len(errors)} problems:\n  " + "\n  ".join(errors[:30]))
        return 1
    return 0


def report(args):
    from .outlook import run_all, to_excel
    res = run_all(args.market.upper(), args.horizon)
    out = DATA_DIR / f"rice_outlook_{args.market.lower()}_{date.today():%Y-%m-%d}.xlsx"
    to_excel(res, out)
    print(f"Wrote {out}")
    return 0


def status(args):
    print(store.freshness().to_string(index=False))
    return 0


def main():
    p = argparse.ArgumentParser(prog="rice_intel")
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update", help="download / refresh data from the portals")
    u.add_argument("--skip-india", action="store_true")
    u.add_argument("--skip-vietnam", action="store_true")
    u.set_defaults(fn=update)
    r = sub.add_parser("report", help="write the forecast workbook (Excel)")
    r.add_argument("--market", default=HOME_MARKET)
    r.add_argument("--horizon", type=int, default=6)
    r.set_defaults(fn=report)
    sub.add_parser("status", help="show what data is downloaded").set_defaults(fn=status)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
