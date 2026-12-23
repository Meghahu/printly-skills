#!/usr/bin/env python3
"""
Printly pricing calculator (v2).

Works for one print job, which may contain several identical pieces.
--grams and --hours are the TOTALS for the job (all selected plates).
--pieces is optional: use it only if several pieces print together in one job.

Outputs:
  - cost breakdown per piece (Material, Machine, Base, Buffer, Final MRP)
  - Minimum Selling Floor and Absolute Price Floor = max(Final MRP, floor)
  - if --market-avg: which pricing Case applies and a suggested range
  - if --candidate: profit, margin, customer savings, and warnings
  - if --qty: a bulk order check (one customer, many pieces, discounted vs retail)

Defaults are Printly's current assumptions:
  filament Rs.1.30/g actual cost, Rs.2.50/g minimum selling floor,
  Rs.25/hr machine, 10% operational buffer, 30% target margin.

Examples:
  python3 calculate_pricing.py --grams 20 --hours 1.5
  python3 calculate_pricing.py --grams 20 --hours 1.5 --market-avg 150 --candidate 149
  python3 calculate_pricing.py --grams 20 --hours 1.5 --qty 10 --retail 149 --candidate 109
  python3 calculate_pricing.py --grams 110.9 --hours 10.87 --waste-grams 95.71 --changes 387 --candidate 199
"""

import argparse
import math


def round_price(x):
    """Round up to a price ending in 9 (e.g. 64.2 -> 69, 112 -> 119)."""
    n = math.ceil(x)
    return n - (n % 10) + 9


def main():
    p = argparse.ArgumentParser(description="Printly pricing calculator v2")
    p.add_argument("--grams", type=float, required=True, help="Total filament grams for the job (all plates)")
    p.add_argument("--hours", type=float, required=True, help="Total print hours for the job (all plates)")
    p.add_argument("--pieces", type=int, default=1, help="Pieces this job makes at once on the plates (default 1). Use only if several pieces print together")
    p.add_argument("--rate-gram", type=float, default=1.30, help="Actual filament cost, Rs per gram (default 1.30)")
    p.add_argument("--min-sell-gram", type=float, default=2.50, help="Minimum selling floor, Rs per gram (default 2.50)")
    p.add_argument("--rate-hour", type=float, default=25.0, help="Machine cost, Rs per hour (default 25)")
    p.add_argument("--buffer", type=float, default=10.0, help="Operational buffer, percent of Base (default 10)")
    p.add_argument("--target-margin", type=float, default=30.0, help="Target profit margin, percent (default 30)")
    p.add_argument("--market-avg", type=float, default=None, help="Average Indian market price of comparables, Rs")
    p.add_argument("--candidate", type=float, default=None, help="Candidate selling price per piece, Rs")
    p.add_argument("--qty", type=int, default=None, help="Bulk order: how many pieces one customer orders at once")
    p.add_argument("--retail", type=float, default=None, help="Single-piece retail price, Rs, to measure bulk discount")
    p.add_argument("--extras", type=float, default=0.0, help="Other cost per piece, Rs: packaging, base, magnets, painting (default 0)")
    p.add_argument("--waste-grams", type=float, default=0.0, help="Purged + Tower grams for the plate, from the slice result")
    p.add_argument("--changes", type=int, default=0, help="Filament change times for the plate, from the slice result")
    p.add_argument("--change-min", type=float, default=1.5, help="Estimated minutes per filament change (default 1.5)")
    a = p.parse_args()
    if a.grams <= 0 or a.hours <= 0:
        p.error("--grams and --hours must be above 0")
    if not 0 <= a.waste_grams < a.grams:
        p.error("--waste-grams must be less than --grams")
    if a.changes < 0 or a.changes * a.change_min / 60 >= a.hours:
        p.error("filament-change time must be less than --hours; check --changes or lower --change-min")

    if a.pieces < 1:
        p.error("--pieces must be at least 1")

    # Per-piece figures: the job totals are shared across the pieces it makes.
    g = a.grams / a.pieces
    h = a.hours / a.pieces
    material = g * a.rate_gram
    machine = h * a.rate_hour
    base = material + machine + a.extras
    buffer_amt = base * a.buffer / 100
    final_mrp = base + buffer_amt
    min_floor = g * a.min_sell_gram
    floor = max(final_mrp, min_floor)

    print("=== Cost per piece ===")
    if a.pieces > 1:
        print(f"(job of {a.pieces} pieces: {a.grams:g} g and {a.hours:g} h shared across them)")
    print(f"Material : {g:.1f} g x Rs.{a.rate_gram:.2f}  = Rs.{material:,.2f}")
    print(f"Machine  : {h:.2f} h x Rs.{a.rate_hour:.2f} = Rs.{machine:,.2f}")
    if a.extras:
        print(f"Extras   : Rs.{a.extras:,.2f}")
    print(f"Base     : Rs.{base:,.2f}")
    print(f"Buffer   : {a.buffer:g}% = Rs.{buffer_amt:,.2f}")
    print(f"Final MRP: Rs.{final_mrp:,.2f}  (break-even incl. buffer)")
    print(f"Min selling floor: {g:.1f} g x Rs.{a.min_sell_gram:.2f} = Rs.{min_floor:,.2f}")
    print(f"ABSOLUTE PRICE FLOOR: Rs.{floor:,.2f}  (never sell below this)")
    print(f"Price for target margin {a.target_margin:g}%: Rs.{round_price(final_mrp / (1 - a.target_margin / 100)):,}")

    if a.waste_grams or a.changes:
        # Purge, tower and change time are roughly fixed per plate (print sequence
        # "By layer"), so extra copies share them. Everything else scales per piece.
        fixed_h = a.changes * a.change_min / 60
        var_g = (a.grams - a.waste_grams) / a.pieces
        var_h = (a.hours - fixed_h) / a.pieces
        print("\n=== Colour waste and pieces per plate (ESTIMATE, re-slice to confirm) ===")
        print(f"Waste (purged + tower): {a.waste_grams:.1f} g = {a.waste_grams / a.grams * 100:.0f}% of the filament")
        for n in sorted({1, 2, 4, 6, 8, a.pieces}):
            pg = a.waste_grams / n + var_g
            ph = fixed_h / n + var_h
            pf = max((pg * a.rate_gram + ph * a.rate_hour + a.extras) * (1 + a.buffer / 100), pg * a.min_sell_gram)
            line = f"{n} per plate: {pg:.1f} g, {ph:.2f} h, floor Rs.{pf:,.0f} each, plate time {ph * n:.1f} h"
            if a.candidate:
                line += f", profit at Rs.{a.candidate:g}: Rs.{a.candidate - pf:,.0f}"
            print(line)

    if a.market_avg is not None:
        print("\n=== Market scenario ===")
        ratio = a.market_avg / floor
        print(f"Market average Rs.{a.market_avg:,.2f} is {ratio:.2f}x the floor")
        if ratio >= 1.5:
            lo, hi = a.market_avg * 0.80, a.market_avg * 0.90
            print(f"Case 1 (market well above floor): Rs.{lo:,.0f} to Rs.{hi:,.0f}  (10-20% below market)")
        elif ratio >= 0.9:
            lo, hi = floor, a.market_avg
            print(f"Case 2 (market close to floor): Rs.{lo:,.0f} to Rs.{hi:,.0f}  (floor up to market average)")
        else:
            print("Case 4 candidate: market is at or under the floor. Comparables may be wrong, or this")
            print("needs value-based pricing. Do not match the market price.")
    elif a.candidate is None:
        lo, hi = floor * 1.15, floor * 1.5
        print("\n=== No market data: Case 3 ===")
        print(f"Suggested range Rs.{lo:,.0f} to Rs.{hi:,.0f}  (15-50% above the floor). Say the data is thin.")

    if a.candidate is not None:
        c = a.candidate
        profit = c - floor
        margin = profit / c * 100 if c else 0
        print("\n=== Candidate price check ===")
        print(f"Candidate Rs.{c:,.2f} per piece")
        print(f"Profit per piece: Rs.{c - final_mrp:,.2f} above Final MRP ({(c - final_mrp) / c * 100:.1f}% margin)")
        if a.market_avg is not None:
            print(f"Customer saves vs market: Rs.{a.market_avg - c:,.2f}")
        if c < floor:
            print("STOP: below the absolute price floor. Do not recommend.")
        elif c < final_mrp * 1.0:
            print("STOP: below Final MRP.")
        elif margin < a.target_margin:
            print(f"Warning: margin {margin:.1f}% is under the {a.target_margin:g}% target.")

    if a.qty is not None:
        # Bulk = one customer orders many pieces at once, at a discount to retail.
        # The floor still applies per piece, whatever the quantity.
        print(f"\n=== Bulk order check: {a.qty} pieces ===")
        print(f"Lowest allowed bulk price per piece: Rs.{floor:,.2f} (the absolute floor)")
        if a.retail is not None:
            lowest_disc = (1 - floor / a.retail) * 100
            print(f"Retail price: Rs.{a.retail:,.2f}. Largest discount possible: {lowest_disc:.1f}%")
        if a.candidate is not None:
            c = a.candidate
            status = "OK" if c >= floor else "BELOW FLOOR: do not offer"
            print(f"Candidate bulk price Rs.{c:,.2f} per piece: {status}")
            if c >= floor:
                print(f"Margin at this price: {(c - final_mrp) / c * 100:.1f}%")
                print(f"Order total: Rs.{c * a.qty:,.0f}  (profit Rs.{(c - final_mrp) * a.qty:,.0f})")
            if a.retail is not None:
                print(f"Customer discount vs retail: {(1 - c / a.retail) * 100:.1f}%")


if __name__ == "__main__":
    main()
