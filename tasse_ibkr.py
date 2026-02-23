#!/usr/bin/env python3
"""
tasse_ibkr.py — Calcolo tasse italiane per conti Interactive Brokers.

Quadri: RT (plusvalenze 26%), RM (redditi capitale 26%), RW (monitoraggio + IVAFE 0,2%)
Metodo: LIFO (default TUIR art. 67) o FIFO
Tassi di cambio: BCE giornalieri (art. 68 TUIR)
IVAFE: metodo analitico per periodi (art. 19 c.20 D.L. 201/2011)

Uso:
  python3 tasse_ibkr.py --csv activity_statement.csv --anno 2025
  python3 tasse_ibkr.py --csv statement.csv --anno 2025 --nome "Mario Rossi" --cf RSSMRA80A01H501Z --conto U1234567
  python3 tasse_ibkr.py --csv statement.csv --anno 2025 --metodo fifo --xlsx output.xlsx

Requisiti: openpyxl (pip install openpyxl)
"""

import argparse
import csv
import io
import json
import os
import sys
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, date, timedelta
from typing import List, Dict, Tuple, Optional

# ── Costanti fiscali ──

TAX_RATE_RT = 0.26       # Imposta sostitutiva plusvalenze
TAX_RATE_RM = 0.26       # Imposta redditi di capitale
IVAFE_RATE = 0.002       # 0,2% annuo
SOGLIA_VALUTA = 51645.69 # Soglia monitoraggio valuta estera


# ══════════════════════════════════════════════════════════════════════
#  TASSI DI CAMBIO BCE
# ══════════════════════════════════════════════════════════════════════

def fetch_ecb_rates(anno: int, cache_dir: str) -> Dict[str, float]:
    """Scarica i tassi giornalieri EUR/USD dalla BCE per l'anno indicato."""
    cache_file = os.path.join(cache_dir, f"ecb_rates_{anno}.json")
    if os.path.exists(cache_file):
        with open(cache_file) as f:
            return json.load(f)

    url = (f"https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A"
           f"?startPeriod={anno}-01-01&endPeriod={anno}-12-31&format=csvdata")
    print(f"Scaricamento tassi BCE {anno}...")
    with urllib.request.urlopen(urllib.request.Request(url), timeout=30) as r:
        data = r.read().decode()

    rates = {}
    reader = csv.DictReader(io.StringIO(data))
    for row in reader:
        # ECB pubblica EUR/USD, noi vogliamo USD→EUR (reciproco)
        rates[row["TIME_PERIOD"]] = round(1.0 / float(row["OBS_VALUE"]), 8)

    with open(cache_file, "w") as f:
        json.dump(rates, f)
    print(f"  ✓ {len(rates)} tassi salvati in {cache_file}")
    return rates


def get_rate(rates: Dict[str, float], dt: str) -> float:
    """Tasso EUR/USD per una data; se festivo, cerca indietro fino a 10 giorni."""
    d = dt[:10]
    if d in rates:
        return rates[d]
    dd = datetime.strptime(d, "%Y-%m-%d")
    for i in range(1, 10):
        prev = (dd - timedelta(days=i)).strftime("%Y-%m-%d")
        if prev in rates:
            return rates[prev]
    raise ValueError(f"Nessun tasso BCE trovato per {d}")


# ══════════════════════════════════════════════════════════════════════
#  PARSING CSV IBKR
# ══════════════════════════════════════════════════════════════════════

def parse_csv(filepath: str) -> Dict[str, list]:
    """Parsa il CSV Activity Statement di IBKR in sezioni."""
    sections = defaultdict(list)
    with open(filepath, newline="", encoding="utf-8") as f:
        for row in csv.reader(f):
            if len(row) >= 3 and row[1].strip() == "Data":
                sections[row[0].strip()].append(row[2:])
    return sections


def parse_number(s: str) -> float:
    s = s.strip().replace(",", "")
    if s in ("--", ""):
        return 0.0
    return float(s)


# ══════════════════════════════════════════════════════════════════════
#  STRUTTURE DATI
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Trade:
    asset_type: str
    currency: str
    symbol: str
    datetime_str: str
    quantity: float
    price: float
    close_price: float
    proceeds: float
    commission: float
    basis: float
    realized_pl: float
    mtm_pl: float
    codes: str

    @property
    def date(self) -> str:
        return self.datetime_str[:10]

    @property
    def code_set(self) -> set:
        return set(c.strip() for c in self.codes.split(";"))


@dataclass
class LotEntry:
    date: str
    quantity: float
    price_usd: float
    commission_usd: float
    rate_eur: float


@dataclass
class LIFOResult:
    symbol: str
    asset_type: str
    open_date: str
    close_date: str
    qty: float
    multiplier: int
    open_price_usd: float
    close_price_usd: float
    open_comm_usd: float
    close_comm_usd: float
    open_rate: float
    close_rate: float
    direction: str  # "long" o "short"
    proceeds_eur: float
    cost_eur: float
    gain_eur: float


# ══════════════════════════════════════════════════════════════════════
#  PARSING TRADE
# ══════════════════════════════════════════════════════════════════════

def parse_trades(sections: Dict) -> List[Trade]:
    trades = []
    for row in sections.get("Dettaglio eseguiti", []):
        if len(row) < 2 or row[0].strip() != "Order":
            continue
        asset_type = row[1].strip()
        currency = row[2].strip()
        symbol = row[3].strip()
        dt = row[4].strip()
        qty = parse_number(row[5])
        price = parse_number(row[6])
        close_price = parse_number(row[7])
        proceeds = parse_number(row[8])
        commission = parse_number(row[9])
        basis = parse_number(row[10])
        realized_pl = parse_number(row[11])
        mtm_pl = parse_number(row[12])
        codes = row[13].strip() if len(row) > 13 else ""
        trades.append(Trade(asset_type, currency, symbol, dt, qty, price,
                            close_price, proceeds, commission, basis,
                            realized_pl, mtm_pl, codes))
    return trades


# Moltiplicatori futures noti (IBKR). Aggiungere altri se necessario.
FUTURES_MULTIPLIERS = {
    "ES": 50,     # E-mini S&P 500
    "MES": 5,     # Micro E-mini S&P 500
    "NQ": 20,     # E-mini NASDAQ 100
    "MNQ": 2,     # Micro E-mini NASDAQ 100
    "YM": 5,      # E-mini Dow
    "MYM": 0.5,   # Micro E-mini Dow
    "RTY": 50,    # E-mini Russell 2000
    "M2K": 5,     # Micro E-mini Russell 2000
    "GC": 100,    # Gold
    "MGC": 10,    # Micro Gold
    "SI": 5000,   # Silver
    "SIL": 1000,  # Micro Silver
    "CL": 1000,   # Crude Oil
    "MCL": 100,   # Micro Crude Oil
    "NG": 10000,  # Natural Gas
    "ZB": 1000,   # 30Y Treasury Bond
    "ZN": 1000,   # 10Y Treasury Note
    "ZF": 1000,   # 5Y Treasury Note
    "6E": 125000, # Euro FX
    "M6E": 12500, # Micro Euro FX
    "6B": 62500,  # British Pound
    "6J": 12500000, # Japanese Yen
    "FGBL": 1000, # Euro-Bund (Eurex)
    "FGBM": 1000, # Euro-Bobl (Eurex)
    "FDAX": 25,   # DAX (Eurex)
    "FSXE": 50,   # Euro Stoxx 50 (Eurex)
    "ESTX50": 10, # Euro Stoxx 50 mini
}


def get_futures_multiplier(symbol: str) -> int:
    """Estrae il moltiplicatore per un contratto futures dal simbolo."""
    # Symbol format: "ESZ5", "MESH5", "CLF6", etc.
    # Try matching progressively shorter prefixes
    base = symbol.rstrip("0123456789")  # strip trailing digits
    # Remove month code (last letter of base)
    for prefix_len in range(len(base), 1, -1):
        prefix = base[:prefix_len]
        if prefix in FUTURES_MULTIPLIERS:
            return FUTURES_MULTIPLIERS[prefix]
    # Default: 1 (user should add to FUTURES_MULTIPLIERS)
    return 1


def parse_forex_trades(sections: Dict, rates: Dict[str, float]) -> list:
    """
    Parsa i trade Forex dall'Activity Statement.
    Forex P&L da trading = differenza tra prezzo di acquisto e vendita della coppia.
    Tassato al 26% nel quadro RT (art. 67 c.1 lett. c-ter TUIR) se soglia superata.
    Restituisce lista di dict con P&L già in EUR.
    """
    forex_results = []
    for row in sections.get("Dettaglio eseguiti", []):
        if len(row) < 2 or row[0].strip() != "Order":
            continue
        asset_type = row[1].strip()
        if asset_type != "Forex":
            continue
        currency = row[2].strip()
        symbol = row[3].strip()
        dt = row[4].strip()
        qty = parse_number(row[5])
        price = parse_number(row[6])
        proceeds = parse_number(row[8])
        commission = parse_number(row[9])
        realized_pl = parse_number(row[11])
        codes = row[13].strip() if len(row) > 13 else ""

        # IBKR fornisce realized_pl in USD per forex trades
        if realized_pl != 0:
            rate = get_rate(rates, dt)
            pl_eur = realized_pl * rate
            forex_results.append({
                "symbol": symbol,
                "date": dt,
                "qty": qty,
                "price": price,
                "proceeds": proceeds,
                "commission": commission,
                "realized_pl_usd": realized_pl,
                "pl_eur": pl_eur,
                "rate": rate,
            })

    return forex_results


# ══════════════════════════════════════════════════════════════════════
#  CALCOLO LIFO / FIFO
# ══════════════════════════════════════════════════════════════════════

def calculate_matching(trades: List[Trade], rates: Dict[str, float],
                       method: str = "lifo") -> Tuple[List[LIFOResult], Dict]:
    """
    Calcola plusvalenze/minusvalenze con metodo LIFO o FIFO.
    LIFO: ultimo lotto aperto viene chiuso per primo (default TUIR art. 67).
    FIFO: primo lotto aperto viene chiuso per primo.
    """
    by_symbol = defaultdict(list)
    for t in trades:
        by_symbol[t.symbol].append(t)

    results = []
    open_positions = {}

    for symbol, sym_trades in sorted(by_symbol.items()):
        sym_trades.sort(key=lambda t: t.datetime_str)
        asset_type = sym_trades[0].asset_type
        if "Opzioni" in asset_type:
            mult = 100
        elif "Futures" in asset_type or "Future" in asset_type:
            mult = get_futures_multiplier(symbol)
        else:
            mult = 1

        lots: List[LotEntry] = []
        direction = 0  # +1=long, -1=short

        for t in sym_trades:
            rate = get_rate(rates, t.date)
            codes = t.code_set

            is_open = "O" in codes
            is_close = bool(codes & {"C", "Ep"})
            is_assign = "A" in codes

            # Assegnazione su azioni: trattata come apertura al prezzo assegnato
            if is_assign and t.asset_type == "Azioni":
                lots.append(LotEntry(t.date, abs(t.quantity), t.price, abs(t.commission), rate))
                direction = 1 if t.quantity > 0 else -1
                continue

            # Assegnazione su opzioni: trattata come chiusura
            if is_assign and "Opzioni" in t.asset_type:
                is_close = True

            if is_open and not is_close:
                lots.append(LotEntry(t.date, abs(t.quantity), t.price, abs(t.commission), rate))
                if direction == 0:
                    direction = 1 if t.quantity > 0 else -1
                continue

            if is_close:
                close_qty = abs(t.quantity)
                close_price = t.price
                close_comm = abs(t.commission)
                close_rate = rate

                remaining = close_qty
                while remaining > 0 and lots:
                    # LIFO: ultimo lotto (-1), FIFO: primo lotto (0)
                    lot_idx = -1 if method == "lifo" else 0
                    lot = lots[lot_idx]
                    matched = min(remaining, lot.quantity)

                    lot_comm = lot.commission_usd * (matched / max(lot.quantity, 1e-12))
                    cl_comm = close_comm * (matched / max(close_qty, 1e-12))

                    if direction == -1:
                        # Short: lot=vendita(open), close=acquisto(close)
                        gross_sell_usd = matched * mult * lot.price_usd
                        gross_buy_usd = matched * mult * close_price
                        proceeds_eur = (gross_sell_usd - lot_comm) * lot.rate_eur
                        cost_eur = (gross_buy_usd + cl_comm) * close_rate
                        dir_str = "short"
                        open_date, close_date = lot.date, t.date
                        open_price, cp = lot.price_usd, close_price
                        open_comm_r, close_comm_r = lot_comm, cl_comm
                        open_rate_r, close_rate_r = lot.rate_eur, close_rate
                    else:
                        # Long: lot=acquisto(open), close=vendita(close)
                        gross_buy_usd = matched * mult * lot.price_usd
                        gross_sell_usd = matched * mult * close_price
                        cost_eur = (gross_buy_usd + lot_comm) * lot.rate_eur
                        proceeds_eur = (gross_sell_usd - cl_comm) * close_rate
                        dir_str = "long"
                        open_date, close_date = lot.date, t.date
                        open_price, cp = lot.price_usd, close_price
                        open_comm_r, close_comm_r = lot_comm, cl_comm
                        open_rate_r, close_rate_r = lot.rate_eur, close_rate

                    results.append(LIFOResult(
                        symbol=symbol, asset_type=asset_type,
                        open_date=open_date, close_date=close_date,
                        qty=matched, multiplier=mult,
                        open_price_usd=open_price, close_price_usd=cp,
                        open_comm_usd=open_comm_r, close_comm_usd=close_comm_r,
                        open_rate=open_rate_r, close_rate=close_rate_r,
                        direction=dir_str,
                        proceeds_eur=proceeds_eur, cost_eur=cost_eur,
                        gain_eur=proceeds_eur - cost_eur,
                    ))

                    lot.quantity -= matched
                    lot.commission_usd -= lot_comm
                    if lot.quantity < 0.001:
                        lots.pop(lot_idx)
                    remaining -= matched

                if remaining > 0.001:
                    print(f"  ⚠️ {symbol}: {remaining:.2f} unità non matchate!")

                if not lots:
                    direction = 0

        if lots:
            open_positions[symbol] = [(l, mult) for l in lots]

    return results, open_positions


# ══════════════════════════════════════════════════════════════════════
#  QUADRO RM: Dividendi, Interessi, Ritenute
# ══════════════════════════════════════════════════════════════════════

def parse_income(sections: Dict, rates: Dict, section_name: str) -> list:
    items = []
    for row in sections.get(section_name, []):
        if len(row) < 4:
            continue
        cur = row[0].strip()
        if cur.startswith("Totale"):
            continue
        dt, desc = row[1].strip(), row[2].strip()
        amt = parse_number(row[3])
        rate = get_rate(rates, dt) if cur == "USD" else 1.0
        items.append({"currency": cur, "date": dt, "description": desc,
                       "amount": amt, "amount_eur": amt * rate, "rate": rate})
    return items


# ══════════════════════════════════════════════════════════════════════
#  QUADRO RW: IVAFE analitica per periodi
# ══════════════════════════════════════════════════════════════════════

def calculate_rw(sections: Dict, rates: Dict, anno: int) -> dict:
    """
    IVAFE con metodo analitico per periodi di versamento.
    Art. 19 c.20 D.L. 201/2011, Circ. AdE 28/E 02/07/2012.
    """
    nav_total = 0
    for row in sections.get("Valore patrimoniale netto", []):
        if len(row) >= 5 and row[0].strip() == "Totale":
            nav_total = parse_number(row[4])

    movements = []
    first_dep = None
    for row in sections.get("Versamenti e prelievi", []):
        if len(row) < 4:
            continue
        cur = row[0].strip()
        if cur == "Totale":
            continue
        try:
            d = datetime.strptime(row[1].strip(), "%Y-%m-%d").date()
            amt = parse_number(row[3])
            movements.append((d, amt))
            if first_dep is None or d < first_dep:
                first_dep = d
        except:
            pass

    fine = date(anno, 12, 31)
    total_days = (fine - first_dep).days + 1 if first_dep else 365

    if not movements:
        ivafe = round(nav_total * IVAFE_RATE * total_days / 365, 2)
        return {"nav": nav_total, "first_deposit": str(first_dep), "days": total_days,
                "ivafe": ivafe, "method": "simple", "periods": []}

    daily_changes = defaultdict(float)
    for d, amt in movements:
        daily_changes[d] += amt

    sorted_dates = sorted(daily_changes.keys())
    balance = 0.0
    periods = []

    prev_date = sorted_dates[0]
    for d in sorted_dates:
        if d > prev_date:
            days = (d - prev_date).days
            contrib = balance * IVAFE_RATE * days / 365
            periods.append((str(prev_date), str(d), round(balance, 2), days, round(contrib, 2)))
        balance += daily_changes[d]
        prev_date = d

    days_last = (fine - prev_date).days + 1
    contrib_last = balance * IVAFE_RATE * days_last / 365
    periods.append((str(prev_date), str(fine), round(balance, 2), days_last, round(contrib_last, 2)))

    ivafe_total = round(sum(p[4] for p in periods), 2)

    return {
        "nav": nav_total,
        "first_deposit": str(first_dep),
        "days": total_days,
        "ivafe": ivafe_total,
        "method": "analytic",
        "periods": periods,
        "nav_final_balance": round(balance, 2),
    }


# ══════════════════════════════════════════════════════════════════════
#  FOREX: Plusvalenze/minusvalenze da valuta estera (art. 67 c.1 lett. c-ter TUIR)
# ══════════════════════════════════════════════════════════════════════

def is_business_day(d: date) -> bool:
    """Lunedì=0 ... Venerdì=4 sono lavorativi (semplificato, senza festivi)."""
    return d.weekday() < 5


def calculate_forex(sections: Dict, trades: List[Trade], rates: Dict[str, float],
                    anno: int, method: str = "lifo") -> dict:
    """
    Calcola plusvalenze/minusvalenze da detenzione di valuta estera.
    Art. 67 c.1 lett. c-ter) TUIR: tassabili al 26% se il saldo in valuta
    supera €51.645,69 per almeno 7 giorni lavorativi consecutivi.

    Metodo: ricostruisce il saldo USD giornaliero, verifica la soglia,
    e calcola il forex P&L con LIFO/FIFO sui lotti di valuta.
    """
    # 1. Raccogliere tutti i movimenti USD (versamenti/prelievi + trade)
    # Ogni acquisto di USD = lotto valuta (deposito, vendita titoli in USD)
    # Ogni vendita di USD = chiusura lotto (prelievo, acquisto titoli in USD)
    usd_flows = []  # (date, amount_usd, rate_eur)  positivo=acquisto USD, negativo=vendita USD

    # Versamenti e prelievi
    for row in sections.get("Versamenti e prelievi", []):
        if len(row) < 4:
            continue
        cur = row[0].strip()
        if cur != "USD" or cur == "Totale":
            continue
        try:
            d = datetime.strptime(row[1].strip(), "%Y-%m-%d").date()
            amt = parse_number(row[3])
            rate = get_rate(rates, row[1].strip())
            usd_flows.append((d, amt, rate))
        except:
            pass

    # Trade: vendita titoli USD genera acquisto USD, acquisto titoli genera vendita USD
    for t in trades:
        if t.currency != "USD":
            continue
        rate = get_rate(rates, t.date)
        # proceeds = entrata USD (vendita), basis = uscita USD (acquisto)
        if t.proceeds > 0:
            usd_flows.append((datetime.strptime(t.date, "%Y-%m-%d").date(), t.proceeds, rate))
        if t.proceeds < 0:
            usd_flows.append((datetime.strptime(t.date, "%Y-%m-%d").date(), t.proceeds, rate))

    # Dividendi e interessi in USD → acquisto USD
    for section_name in ["Dividendi", "Interessi"]:
        for row in sections.get(section_name, []):
            if len(row) < 4:
                continue
            cur = row[0].strip()
            if cur != "USD" or cur.startswith("Totale"):
                continue
            try:
                d = datetime.strptime(row[1].strip(), "%Y-%m-%d").date()
                amt = parse_number(row[3])
                rate = get_rate(rates, row[1].strip())
                usd_flows.append((d, amt, rate))
            except:
                pass

    # Commissioni e ritenute
    for section_name in ["Ritenute alla fonte"]:
        for row in sections.get(section_name, []):
            if len(row) < 4:
                continue
            cur = row[0].strip()
            if cur != "USD" or cur.startswith("Totale"):
                continue
            try:
                d = datetime.strptime(row[1].strip(), "%Y-%m-%d").date()
                amt = parse_number(row[3])
                rate = get_rate(rates, row[1].strip())
                usd_flows.append((d, amt, rate))
            except:
                pass

    if not usd_flows:
        return {"threshold_exceeded": False, "max_eur": 0, "consecutive_days": 0,
                "forex_pl": 0, "forex_tax": 0, "details": [], "daily_balances": []}

    usd_flows.sort(key=lambda x: x[0])

    # 2. Ricostruire saldo giornaliero USD e verificare soglia
    start_date = usd_flows[0][0]
    end_date = date(anno, 12, 31)
    daily_balance_usd = 0.0
    flow_by_date = defaultdict(list)
    for d, amt, rate in usd_flows:
        flow_by_date[d].append((amt, rate))

    # Track daily EUR equivalent and consecutive business days over threshold
    consecutive_biz_days = 0
    max_consecutive = 0
    threshold_ever_exceeded = False
    max_eur_balance = 0.0
    daily_log = []  # for reporting

    current = start_date
    while current <= end_date:
        for amt, rate in flow_by_date.get(current, []):
            daily_balance_usd += amt

        eur_equiv = abs(daily_balance_usd) * get_rate(rates, current.strftime("%Y-%m-%d"))
        max_eur_balance = max(max_eur_balance, eur_equiv)

        if is_business_day(current):
            if eur_equiv > SOGLIA_VALUTA:
                consecutive_biz_days += 1
                if consecutive_biz_days >= 7:
                    threshold_ever_exceeded = True
            else:
                max_consecutive = max(max_consecutive, consecutive_biz_days)
                consecutive_biz_days = 0

        # Log first of month + threshold crossings for report
        if current.day == 1 or (consecutive_biz_days == 7 and threshold_ever_exceeded):
            daily_log.append((current.strftime("%Y-%m-%d"), round(daily_balance_usd, 2),
                              round(eur_equiv, 2), consecutive_biz_days))

        current += timedelta(days=1)

    max_consecutive = max(max_consecutive, consecutive_biz_days)

    # 3. Se soglia non superata, niente forex P&L
    if not threshold_ever_exceeded:
        return {
            "threshold_exceeded": False,
            "max_eur": round(max_eur_balance, 2),
            "max_consecutive_days": max_consecutive,
            "forex_pl": 0,
            "forex_tax": 0,
            "details": [],
            "daily_balances": daily_log,
        }

    # 4. Soglia superata → calcola forex P&L con LIFO/FIFO sui lotti di valuta
    # Ogni ingresso USD positivo = lotto acquistato al tasso BCE del giorno
    # Ogni uscita USD negativa = chiusura lotto, P&L = diff tassi
    forex_lots = []  # (date, usd_amount, rate_eur)
    forex_results = []  # (date_open, date_close, usd_amount, rate_open, rate_close, pl_eur)

    for d, amt, rate in usd_flows:
        if amt > 0:
            # Acquisto USD
            forex_lots.append([d, amt, rate])
        elif amt < 0:
            # Vendita USD → chiusura lotti
            remaining = abs(amt)
            while remaining > 0.01 and forex_lots:
                lot_idx = -1 if method == "lifo" else 0
                lot = forex_lots[lot_idx]
                matched = min(remaining, lot[1])

                # P&L = USD × (tasso_chiusura - tasso_apertura)
                # Se tasso_chiusura > tasso_apertura → EUR si è svalutato → guadagno in EUR
                pl_eur = matched * (rate - lot[2])

                forex_results.append((
                    lot[0].strftime("%Y-%m-%d"),
                    d.strftime("%Y-%m-%d"),
                    round(matched, 2),
                    lot[2],  # rate open
                    rate,    # rate close
                    round(pl_eur, 2),
                ))

                lot[1] -= matched
                if lot[1] < 0.01:
                    forex_lots.pop(lot_idx)
                remaining -= matched

    total_forex_pl = sum(r[5] for r in forex_results)
    forex_tax = max(0, total_forex_pl * TAX_RATE_RT)

    return {
        "threshold_exceeded": True,
        "max_eur": round(max_eur_balance, 2),
        "max_consecutive_days": max_consecutive,
        "forex_pl": round(total_forex_pl, 2),
        "forex_tax": round(forex_tax, 2),
        "details": forex_results,
        "daily_balances": daily_log,
    }


# ══════════════════════════════════════════════════════════════════════
#  CALCOLO COMPLETO
# ══════════════════════════════════════════════════════════════════════

def run_calculation(csv_file: str, anno: int, method: str = "lifo",
                    cache_dir: str = None, minusvalenze_pregresse: float = 0.0,
                    minus_by_year: dict = None) -> dict:
    """Esegue il calcolo completo e restituisce tutti i risultati."""
    if cache_dir is None:
        cache_dir = os.path.dirname(os.path.abspath(csv_file))

    rates = fetch_ecb_rates(anno, cache_dir)
    sections = parse_csv(csv_file)
    trades = parse_trades(sections)

    stock_trades = [t for t in trades if t.asset_type == "Azioni"]
    option_trades = [t for t in trades if "Opzioni" in t.asset_type]
    futures_trades = [t for t in trades if "Future" in t.asset_type or "Futures" in t.asset_type]

    print(f"Trade: {len(stock_trades)} azioni, {len(option_trades)} opzioni, {len(futures_trades)} futures")

    stock_results, stock_open = calculate_matching(stock_trades, rates, method)
    option_results, option_open = calculate_matching(option_trades, rates, method)
    futures_results, futures_open = calculate_matching(futures_trades, rates, method)
    all_results = stock_results + option_results + futures_results

    # Forex trading P&L
    forex_trading = parse_forex_trades(sections, rates)
    forex_trading_pl = sum(f["pl_eur"] for f in forex_trading)
    if forex_trading:
        print(f"  Forex trading: {len(forex_trading)} operazioni, P&L {forex_trading_pl:+,.2f} EUR")

    # RT
    stock_plus = sum(r.gain_eur for r in stock_results if r.gain_eur > 0)
    stock_minus = sum(r.gain_eur for r in stock_results if r.gain_eur < 0)
    opt_plus = sum(r.gain_eur for r in option_results if r.gain_eur > 0)
    opt_minus = sum(r.gain_eur for r in option_results if r.gain_eur < 0)
    fut_plus = sum(r.gain_eur for r in futures_results if r.gain_eur > 0)
    fut_minus = sum(r.gain_eur for r in futures_results if r.gain_eur < 0)
    forex_trd_plus = sum(f["pl_eur"] for f in forex_trading if f["pl_eur"] > 0)
    forex_trd_minus = sum(f["pl_eur"] for f in forex_trading if f["pl_eur"] < 0)

    total_gain = (stock_plus + stock_minus + opt_plus + opt_minus +
                  fut_plus + fut_minus + forex_trd_plus + forex_trd_minus)

    # Save raw gain before any adjustments
    gain_raw = total_gain

    # ── Minusvalenze pregresse per anno (art. 68 c.5 TUIR: max 4 anni) ──
    # minus_by_year: {anno_di_maturazione: importo}
    # Le minusvalenze scadono dopo 4 anni: anno X usabile fino a dichiarazione anno X+4
    # Si compensano in ordine cronologico (le più vecchie prima)
    if minus_by_year is None and minusvalenze_pregresse > 0:
        # Fallback: se non c'è dettaglio per anno, assume anno-1
        minus_by_year = {anno - 1: minusvalenze_pregresse}
    elif minus_by_year is None:
        minus_by_year = {}

    # Filtra per scadenza: anno_maturazione + 4 >= anno fiscale corrente
    minus_valid = {}     # {anno: importo} — solo quelle ancora valide
    minus_expired = {}   # {anno: importo} — scadute
    for y, amt in sorted(minus_by_year.items()):
        if amt <= 0:
            continue
        if y + 4 >= anno:
            minus_valid[y] = amt
        else:
            minus_expired[y] = amt
            print(f"  ⚠ Minusvalenze anno {y}: €{amt:,.2f} SCADUTE (limite: {y+4})")

    # Applica le valide in ordine cronologico (le più vecchie prima — FIFO sulle minus)
    minus_applied_detail = {}  # {anno: importo_applicato}
    minus_preg_applied = 0.0
    remaining_gain = total_gain
    for y in sorted(minus_valid.keys()):
        if remaining_gain <= 0:
            break
        applied = min(minus_valid[y], remaining_gain)
        minus_applied_detail[y] = applied
        minus_preg_applied += applied
        remaining_gain -= applied
        print(f"  Minusvalenze anno {y}: compensate €{applied:,.2f}" +
              (f" (residuo anno {y}: €{minus_valid[y] - applied:,.2f})" if applied < minus_valid[y] else " (esaurite)"))

    if minus_preg_applied > 0:
        total_gain -= minus_preg_applied

    # Calcola residuo per anno (non utilizzate, non scadute)
    minus_residue_by_year = {}
    for y, amt in sorted(minus_valid.items()):
        used = minus_applied_detail.get(y, 0)
        residue = amt - used
        if residue > 0:
            minus_residue_by_year[y] = residue

    tax_rt = max(0, total_gain * TAX_RATE_RT)

    # RM
    dividends = parse_income(sections, rates, "Dividendi")
    interests = parse_income(sections, rates, "Interessi")
    withholdings = parse_income(sections, rates, "Ritenute alla fonte")

    total_div = sum(d["amount_eur"] for d in dividends)
    total_int = sum(i["amount_eur"] for i in interests)
    div_wht = sum(w["amount_eur"] for w in withholdings if "Dividendo" in w["description"])
    int_wht = sum(w["amount_eur"] for w in withholdings if "Interesse" in w["description"])

    div_credit = min(abs(div_wht), total_div * TAX_RATE_RM)
    int_paid = abs(int_wht)
    int_due = total_int * TAX_RATE_RM
    rm_to_pay = max(0, total_div * TAX_RATE_RM - div_credit) + max(0, int_due - int_paid)

    # RW
    rw = calculate_rw(sections, rates, anno)

    # Forex
    forex = calculate_forex(sections, trades, rates, anno, method)
    if forex["threshold_exceeded"]:
        print(f"  ⚠️ Soglia valuta estera superata! Max €{forex['max_eur']:,.2f} per {forex['max_consecutive_days']}gg")
        print(f"     Forex P&L: {forex['forex_pl']:+,.2f} EUR → Imposta: {forex['forex_tax']:.2f} EUR")
        # Forex P&L va aggiunto al quadro RT
        total_gain += forex["forex_pl"]
        tax_rt = max(0, total_gain * TAX_RATE_RT)
    else:
        print(f"  ✓ Soglia valuta estera non superata (max €{forex['max_eur']:,.2f}, {forex['max_consecutive_days']}gg consecutivi)")

    total_tax = tax_rt + rm_to_pay + rw["ivafe"]

    return {
        "anno": anno,
        "method": method,
        "rates": rates,
        "results": all_results,
        "stock_results": stock_results,
        "option_results": option_results,
        "futures_results": futures_results,
        "forex_trading": forex_trading,
        "open_positions": {**stock_open, **option_open, **futures_open},
        "rt": {
            "stock_plus": stock_plus, "stock_minus": stock_minus,
            "option_plus": opt_plus, "option_minus": opt_minus,
            "futures_plus": fut_plus, "futures_minus": fut_minus,
            "forex_trading_plus": forex_trd_plus, "forex_trading_minus": forex_trd_minus,
            "minusvalenze_pregresse": sum(minus_by_year.values()) if minus_by_year else 0,
            "minus_by_year": minus_by_year,           # input: {anno: importo}
            "minus_valid": minus_valid,                # valide (non scadute)
            "minus_expired": minus_expired,            # scadute
            "minus_applied_detail": minus_applied_detail,  # {anno: importo_compensato}
            "minus_preg_applied": minus_preg_applied,  # totale compensato
            "minus_residue_by_year": minus_residue_by_year,  # {anno: residuo}
            "gain_raw": gain_raw,
            # Nuove minusvalenze anno corrente (se total_gain < 0 dopo compensazione)
            "minus_new_year": abs(min(0, total_gain)),
            # Minusvalenze da riportare = residue pregresse + nuove anno corrente
            # (ognuna con il suo anno, per la prossima Sezione VII)
            "minus_next_rt": {**minus_residue_by_year,
                              **(({anno: abs(min(0, total_gain))} if total_gain < 0 else {}))},
            "minus_next_rt_total": sum(minus_residue_by_year.values()) + abs(min(0, total_gain)),
            "total_gain": total_gain, "tax": tax_rt,
        },
        "rm": {
            "items": [
                {"label": "Dividendi", "gross": total_div, "withholding": div_wht},
                {"label": "Interessi", "gross": total_int, "withholding": int_wht},
            ],
            "total_gross": total_div + total_int,
            "total_withholding": div_wht + int_wht,
            "to_pay": rm_to_pay,
            "dividends": dividends, "interests": interests, "withholdings": withholdings,
        },
        "rw": rw,
        "forex": forex,
        "total_tax": total_tax,
    }


# ══════════════════════════════════════════════════════════════════════
#  OUTPUT: TESTO (console + file .txt)
# ══════════════════════════════════════════════════════════════════════

def output_text(data: dict, config: dict, output_file: str = None):
    """Stampa riepilogo testuale su console e opzionalmente su file."""
    out = []

    def p(s=""):
        print(s)
        out.append(s)

    anno = data["anno"]
    method = data["method"].upper()
    rt = data["rt"]
    rm = data["rm"]
    rw = data["rw"]

    p("=" * 70)
    p(f"  CALCOLO TASSE {anno} — IBKR {config['account']}")
    p(f"  {config['name']} (CF: {config['cf']})")
    p(f"  Metodo: {method} (art. 67 TUIR)")
    p("=" * 70)

    p(f"\n── QUADRO RT — Plusvalenze / Minusvalenze (26%) ──")
    p(f"  Azioni:       plus {rt['stock_plus']:>+12.2f}  minus {rt['stock_minus']:>+12.2f}  netto {rt['stock_plus']+rt['stock_minus']:>+12.2f} EUR")
    p(f"  Opzioni:      plus {rt['option_plus']:>+12.2f}  minus {rt['option_minus']:>+12.2f}  netto {rt['option_plus']+rt['option_minus']:>+12.2f} EUR")
    if rt.get("futures_plus", 0) or rt.get("futures_minus", 0):
        p(f"  Futures:      plus {rt['futures_plus']:>+12.2f}  minus {rt['futures_minus']:>+12.2f}  netto {rt['futures_plus']+rt['futures_minus']:>+12.2f} EUR")
    if rt.get("forex_trading_plus", 0) or rt.get("forex_trading_minus", 0):
        p(f"  Forex trade:  plus {rt['forex_trading_plus']:>+12.2f}  minus {rt['forex_trading_minus']:>+12.2f}  netto {rt['forex_trading_plus']+rt['forex_trading_minus']:>+12.2f} EUR")
    if rt.get("minus_preg_applied", 0) > 0:
        p(f"  Minus. pregresse:                                    {-rt['minus_preg_applied']:>+12.2f} EUR")
    p(f"  TOTALE RT:                                           {rt['total_gain']:>+12.2f} EUR")
    p(f"  Imposta RT (26%):                                    {rt['tax']:>12.2f} EUR")
    # Minusvalenze scadute
    if rt.get("minus_expired"):
        for y in sorted(rt["minus_expired"].keys()):
            p(f"  ✗ Minusvalenze anno {y}: {rt['minus_expired'][y]:>12.2f} EUR — SCADUTE (limite {y+4})")

    # Minusvalenze da riportare nel prossimo Quadro RT (Sezione VII)
    minus_next = rt.get("minus_next_rt", {})
    minus_next_total = rt.get("minus_next_rt_total", 0)
    if minus_next_total > 0:
        p(f"\n  ➜ MINUSVALENZE DA RIPORTARE NEL PROSSIMO RT (Sez. VII):")
        for y in sorted(minus_next.keys()):
            if minus_next[y] > 0:
                scadenza = y + 4
                p(f"    Anno {y}: {minus_next[y]:>12.2f} EUR  (scade {scadenza})")
        p(f"    {'─' * 40}")
        p(f"    TOTALE:  {minus_next_total:>12.2f} EUR")
    elif rt.get("minusvalenze_pregresse", 0) > 0:
        p(f"  ✓ Minusvalenze pregresse interamente compensate")

    p(f"\n── QUADRO RM — Redditi di Capitale ──")
    p(f"  Lordo: {rm['total_gross']:.2f} EUR  |  Ritenute: {rm['total_withholding']:.2f} EUR")
    p(f"  RM DA VERSARE: {rm['to_pay']:.2f} EUR")

    p(f"\n── QUADRO RW — IVAFE ({rw['method']}) ──")
    p(f"  NAV al 31/12: {rw['nav']:.2f} EUR")
    if rw.get("periods"):
        p(f"  {'Periodo':<25} {'Valore':>12} {'Giorni':>6} {'IVAFE':>10}")
        for start, end, bal, days, contrib in rw["periods"]:
            p(f"  {start} → {end:<12} {bal:>12,.2f} {days:>6} {contrib:>10.2f}")
    p(f"  IVAFE TOTALE: {rw['ivafe']:.2f} EUR")

    # Forex
    forex = data.get("forex", {})
    if forex.get("threshold_exceeded"):
        p(f"\n── VALUTA ESTERA — Forex P&L (art. 67 c.1 lett. c-ter TUIR) ──")
        p(f"  ⚠️ Soglia €51.645,69 superata per ≥7gg lavorativi consecutivi")
        p(f"  Max saldo EUR equivalente: {forex['max_eur']:,.2f} EUR")
        p(f"  Giorni lavorativi consecutivi: {forex['max_consecutive_days']}")
        p(f"  Forex P&L ({method}): {forex['forex_pl']:+,.2f} EUR")
        if forex["details"]:
            p(f"  Dettaglio (primi 10):")
            for i, (do, dc, amt, ro, rc, pl) in enumerate(forex["details"][:10]):
                p(f"    {do} → {dc}  ${amt:>12,.2f}  rate {ro:.6f}→{rc:.6f}  P&L {pl:+,.2f}")
    else:
        p(f"\n── VALUTA ESTERA ──")
        p(f"  ✓ Soglia €51.645,69 non superata (max €{forex.get('max_eur', 0):,.2f}, "
          f"{forex.get('max_consecutive_days', 0)}gg consecutivi)")

    p(f"\n{'═' * 70}")
    p(f"  RT (26%):    {rt['tax']:>10.2f} EUR")
    if forex.get("threshold_exceeded") and forex["forex_pl"] != 0:
        p(f"    (include forex P&L {forex['forex_pl']:+,.2f})")
    p(f"  RM:          {rm['to_pay']:>10.2f} EUR")
    p(f"  IVAFE:       {rw['ivafe']:>10.2f} EUR")
    p(f"  ─────────────────────────")
    p(f"  TOTALE:      {data['total_tax']:>10.2f} EUR")
    p(f"{'═' * 70}")

    p(f"\n⚠️  Calcoli indicativi — verificare con commercialista")
    p(f"   Scadenza dichiarazione: 31 ottobre {anno + 1}")

    if output_file:
        with open(output_file, "w") as f:
            f.write("\n".join(out))
        print(f"\n✅ Salvato: {output_file}")


# ══════════════════════════════════════════════════════════════════════
#  OUTPUT: XLSX
# ══════════════════════════════════════════════════════════════════════

def output_xlsx(data: dict, config: dict, output_file: str):
    """Genera file XLSX con 4 fogli: Copertina, Riepilogo Fiscale, Transazioni, Tassi BCE."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("❌ openpyxl non installato. Installa con: pip install openpyxl")
        sys.exit(1)

    # Stili
    HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
    AMBER_FILL = PatternFill("solid", fgColor="FFF3E0")
    GREEN_BG = PatternFill("solid", fgColor="E8F8F5")
    RED_BG = PatternFill("solid", fgColor="FDEDEC")
    WHITE_FONT = Font(bold=True, color="FFFFFF", size=11)
    BOLD = Font(bold=True, size=11)
    BOLD_14 = Font(bold=True, size=14)
    NORMAL = Font(size=11)
    SMALL = Font(size=10, color="666666")
    EUR = '#,##0.00'
    USD = '$ #,##0.00'
    RATE = '0.00000000'

    def hdr(ws, row, cols, fill=HEADER_FILL):
        for c in range(1, cols + 1):
            cell = ws.cell(row=row, column=c)
            cell.fill = fill
            cell.font = WHITE_FONT
            cell.alignment = Alignment(horizontal="center")

    def amber_row(ws, row, cols):
        for c in range(1, cols + 1):
            cell = ws.cell(row=row, column=c)
            cell.fill = AMBER_FILL
            cell.font = BOLD

    def eur_cell(ws, row, col, val, bold=False):
        c = ws.cell(row=row, column=col, value=val)
        c.number_format = EUR
        if bold:
            c.font = BOLD
        if isinstance(val, (int, float)):
            c.fill = GREEN_BG if val > 0 else RED_BG if val < 0 else PatternFill()
        return c

    anno = data["anno"]
    method = data["method"].upper()
    rt = data["rt"]
    rm = data["rm"]
    rw = data["rw"]
    results = data["results"]
    rates = data["rates"]
    stock_results = data["stock_results"]
    option_results = data["option_results"]
    open_positions = data.get("open_positions", {})

    # Period string for headers
    first_dep = rw.get("first_deposit", "")
    period_str = f"{first_dep} – {anno}-12-31" if first_dep else f"anno {anno}"
    # Short format
    try:
        from datetime import datetime as _dt
        _fd = _dt.strptime(first_dep, "%Y-%m-%d")
        period_short = f"{_fd.strftime('%d/%m/%Y')} – 31/12/{anno}"
    except:
        period_short = period_str

    wb = Workbook()

    # ════════════════════════════════════════
    # FOGLIO 1: Copertina
    # ════════════════════════════════════════
    wc = wb.active
    wc.title = "Copertina"
    wc.sheet_properties.tabColor = "1F4E79"
    wc.column_dimensions["A"].width = 3
    wc.column_dimensions["B"].width = 35
    wc.column_dimensions["C"].width = 25
    wc.column_dimensions["D"].width = 20

    wc.cell(row=2, column=2, value=f"CALCOLO TASSE {anno}").font = BOLD_14
    wc.cell(row=3, column=2, value=f"Conto IBKR {config['account']} — {config['name']}").font = NORMAL
    wc.cell(row=4, column=2, value=f"Periodo: {period_short} · Metodo {method} (art. 67 TUIR)").font = NORMAL

    # Riepilogo principale
    wc.cell(row=6, column=2, value="RIEPILOGO PRINCIPALE").font = BOLD
    hdr(wc, 8, 4)
    wc.cell(row=8, column=2, value="Descrizione")
    wc.cell(row=8, column=3, value="Valore")
    wc.cell(row=8, column=4, value="Imposta")

    cover_rows = [
        ("Plusvalenze Azioni", rt["stock_plus"], "-"),
        ("Plusvalenze Opzioni", rt["option_plus"], "-"),
        ("Minusvalenze Azioni", rt["stock_minus"], "-"),
        ("Minusvalenze Opzioni", rt["option_minus"], "-"),
    ]
    if rt.get("futures_plus") or rt.get("futures_minus"):
        cover_rows.append(("Plusvalenze Futures", rt["futures_plus"], "-"))
        cover_rows.append(("Minusvalenze Futures", rt["futures_minus"], "-"))
    if rt.get("forex_trading_plus") or rt.get("forex_trading_minus"):
        cover_rows.append(("Forex Trading P&L", rt["forex_trading_plus"] + rt["forex_trading_minus"], "-"))
    if rt.get("minus_preg_applied", 0) > 0:
        cover_rows.append(("Minus. pregresse applicate", -rt["minus_preg_applied"], "-"))
    cover_rows += [
        ("NETTO Plusvalenze", "-", rt["total_gain"]),
        ("Imposta RT 26%", "-", rt["tax"]),
    ]
    if rt.get("minus_next_rt_total", 0) > 0:
        cover_rows.append(("⚠ Minus. da riportare nel prossimo RT", "-", rt["minus_next_rt_total"]))
    cover_rows += [
        ("Dividendi + Interessi (netto)", "-", rm["total_gross"] + rm["total_withholding"]),
        ("Imposta RM 26%", "-", rm["to_pay"]),
        ("IVAFE", "-", rw["ivafe"]),
    ]
    for i, (desc, val, imp) in enumerate(cover_rows, 9):
        wc.cell(row=i, column=2, value=desc).font = NORMAL
        if isinstance(val, (int, float)):
            c = wc.cell(row=i, column=3, value=round(val, 2))
            c.number_format = EUR
        else:
            wc.cell(row=i, column=3, value=val)
        if isinstance(imp, (int, float)):
            c = wc.cell(row=i, column=4, value=round(imp, 2))
            c.number_format = EUR
        else:
            wc.cell(row=i, column=4, value=imp)

    # Totale da versare
    tot_row = 9 + len(cover_rows)
    amber_row(wc, tot_row, 4)
    wc.cell(row=tot_row, column=2, value="TOTALE DA VERSARE")
    wc.cell(row=tot_row, column=3, value="-")
    c = wc.cell(row=tot_row, column=4, value=round(data["total_tax"], 2))
    c.number_format = EUR

    # Indice fogli
    idx_start = tot_row + 3
    wc.cell(row=idx_start, column=2, value="INDICE FOGLI").font = BOLD
    hdr(wc, idx_start + 2, 3)
    wc.cell(row=idx_start + 2, column=2, value="Foglio")
    wc.cell(row=idx_start + 2, column=3, value="Descrizione")
    sheets_idx = [
        ("Riepilogo Fiscale", "Quadri RT, RM, RW con dettaglio calcoli"),
        ("Transazioni", "Dettaglio operazioni azioni e opzioni"),
        ("Tassi BCE", "Tassi di cambio EUR/USD giornalieri"),
    ]
    for i, (name, desc) in enumerate(sheets_idx, idx_start + 3):
        wc.cell(row=i, column=2, value=name).font = NORMAL
        wc.cell(row=i, column=3, value=desc).font = NORMAL

    # Note
    note_start = idx_start + 3 + len(sheets_idx) + 2
    wc.cell(row=note_start, column=2, value="NOTE").font = BOLD
    notes = [
        f"• Metodo {method} (art. 67 TUIR) — default fiscale italiano",
        "• Tassi di cambio BCE giornalieri per ogni transazione (art. 68 TUIR)",
        f"• Minusvalenze compensabili entro 4 anni (fino al {anno + 4})",
        f"• Scadenza dichiarazione: 31 ottobre {anno + 1}",
        "• Calcoli indicativi — verificare con commercialista",
    ]
    for i, note in enumerate(notes, note_start + 2):
        wc.cell(row=i, column=2, value=note).font = NORMAL

    # ════════════════════════════════════════
    # FOGLIO 2: Riepilogo Fiscale
    # ════════════════════════════════════════
    ws = wb.create_sheet("Riepilogo Fiscale")
    ws.sheet_properties.tabColor = "1F4E79"
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 45
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 18
    ws.column_dimensions["E"].width = 18
    ws.column_dimensions["F"].width = 18
    ws.column_dimensions["G"].width = 3

    r = 2
    ws.cell(row=r, column=2, value=f"CALCOLO TASSE {anno}").font = BOLD_14
    r += 1
    ws.cell(row=r, column=2, value=f"Conto IBKR {config['account']} — {config['name']}").font = NORMAL
    r += 1
    ws.cell(row=r, column=2, value=f"Periodo: {period_short} · Metodo {method} (art. 67 TUIR)").font = NORMAL
    r += 2

    # ── QUADRO RT ──
    ws.cell(row=r, column=2, value="QUADRO RT — Plusvalenze e Minusvalenze").font = BOLD
    r += 1
    hdr(ws, r, 5)
    ws.cell(row=r, column=2, value="Strumento")
    ws.cell(row=r, column=3, value="Plusvalenze €")
    ws.cell(row=r, column=4, value="Minusvalenze €")
    ws.cell(row=r, column=5, value="Netto €")
    r += 1

    rt_items = [("Azioni", rt["stock_plus"], rt["stock_minus"]),
                ("Opzioni", rt["option_plus"], rt["option_minus"])]
    if rt.get("futures_plus") or rt.get("futures_minus"):
        rt_items.append(("Futures", rt["futures_plus"], rt["futures_minus"]))
    if rt.get("forex_trading_plus") or rt.get("forex_trading_minus"):
        rt_items.append(("Forex Trading", rt["forex_trading_plus"], rt["forex_trading_minus"]))

    all_plus = sum(x[1] for x in rt_items)
    all_minus = sum(x[2] for x in rt_items)

    for label, plus, minus in rt_items:
        ws.cell(row=r, column=2, value=label).font = NORMAL
        eur_cell(ws, r, 3, plus)
        eur_cell(ws, r, 4, minus)
        ws.cell(row=r, column=5, value=plus + minus).number_format = EUR
        r += 1

    # Minusvalenze pregresse
    if rt.get("minus_preg_applied", 0) > 0:
        ws.cell(row=r, column=2, value="Minus. pregresse applicate").font = NORMAL
        ws.cell(row=r, column=5, value=-rt["minus_preg_applied"]).number_format = EUR
        r += 1

    # Totale RT
    amber_row(ws, r, 5)
    ws.cell(row=r, column=2, value="TOTALE")
    eur_cell(ws, r, 3, all_plus, bold=True)
    eur_cell(ws, r, 4, all_minus, bold=True)
    c = ws.cell(row=r, column=5, value=rt["total_gain"])
    c.number_format = EUR
    c.font = BOLD
    r += 1
    ws.cell(row=r, column=2, value="Imposta 26%").font = BOLD
    c = ws.cell(row=r, column=5, value=rt["tax"])
    c.number_format = EUR
    c.font = BOLD
    # Minusvalenze scadute
    if rt.get("minus_expired"):
        r += 1
        for y in sorted(rt["minus_expired"].keys()):
            ws.cell(row=r, column=2, value=f"✗ Minusvalenze anno {y} — SCADUTE (limite {y+4})").font = Font(
                name="Calibri", italic=True, size=10, color="CC0000")
            ws.cell(row=r, column=5, value=rt["minus_expired"][y]).number_format = EUR
            r += 1

    # Minusvalenze da riportare nel prossimo RT (Sezione VII)
    minus_next = rt.get("minus_next_rt", {})
    minus_next_total = rt.get("minus_next_rt_total", 0)
    if minus_next_total > 0:
        r += 1
        ws.cell(row=r, column=2, value="MINUSVALENZE DA RIPORTARE NEL PROSSIMO RT (Sez. VII)").font = Font(
            name="Calibri", bold=True, size=10, color="CC6600")
        r += 1
        # Header
        ws.cell(row=r, column=2, value="Anno maturazione").font = SMALL
        ws.cell(row=r, column=3, value="Importo €").font = SMALL
        ws.cell(row=r, column=4, value="Scadenza").font = SMALL
        r += 1
        for y in sorted(minus_next.keys()):
            if minus_next[y] > 0:
                ws.cell(row=r, column=2, value=y).font = NORMAL
                ws.cell(row=r, column=3, value=minus_next[y]).number_format = EUR
                ws.cell(row=r, column=4, value=y + 4).font = NORMAL
                r += 1
        amber_row(ws, r, 5)
        ws.cell(row=r, column=2, value="Totale da riportare").font = BOLD
        c = ws.cell(row=r, column=3, value=minus_next_total)
        c.number_format = EUR
        c.font = BOLD
    elif rt.get("minusvalenze_pregresse", 0) > 0:
        r += 1
        ws.cell(row=r, column=2, value="✓ Minusvalenze pregresse interamente compensate").font = Font(
            name="Calibri", italic=True, size=10, color="008800")
    r += 2

    # ── QUADRO RM ──
    ws.cell(row=r, column=2, value="QUADRO RM — Redditi di Capitale").font = BOLD
    r += 1
    hdr(ws, r, 5)
    ws.cell(row=r, column=2, value="Tipo Reddito")
    ws.cell(row=r, column=3, value="Lordo €")
    ws.cell(row=r, column=4, value="Ritenuta €")
    ws.cell(row=r, column=5, value="Netto €")
    r += 1

    for item in rm["items"]:
        ws.cell(row=r, column=2, value=item["label"]).font = NORMAL
        ws.cell(row=r, column=3, value=item["gross"]).number_format = EUR
        c = ws.cell(row=r, column=4, value=item["withholding"])
        c.number_format = EUR
        c.fill = RED_BG
        ws.cell(row=r, column=5, value=item["gross"] + item["withholding"]).number_format = EUR
        r += 1

    amber_row(ws, r, 5)
    ws.cell(row=r, column=2, value="TOTALE")
    ws.cell(row=r, column=3, value=rm["total_gross"]).number_format = EUR
    ws.cell(row=r, column=4, value=rm["total_withholding"]).number_format = EUR
    ws.cell(row=r, column=5, value=rm["total_gross"] + rm["total_withholding"]).number_format = EUR
    r += 1
    ws.cell(row=r, column=2, value="Imposta 26% su redditi").font = BOLD
    c = ws.cell(row=r, column=5, value=rm["to_pay"])
    c.number_format = EUR
    c.font = BOLD
    r += 2

    # ── QUADRO RW ──
    ws.cell(row=r, column=2, value="QUADRO RW — Monitoraggio + IVAFE").font = BOLD
    r += 1
    ws.cell(row=r, column=2, value="Metodo di calcolo:").font = BOLD
    ws.cell(row=r, column=3, value="Analitico per periodi (art. 19 c.20 D.L. 201/2011)").font = NORMAL
    r += 1
    ws.cell(row=r, column=2, value="NAV al 31/12/2025:").font = BOLD
    ws.cell(row=r, column=3, value=rw["nav"]).number_format = EUR
    r += 1
    ws.cell(row=r, column=2, value="Primo versamento:").font = BOLD
    ws.cell(row=r, column=3, value=rw.get("first_deposit", "")).font = NORMAL
    r += 2

    if rw.get("periods"):
        ws.cell(row=r, column=2, value="Dettaglio periodi IVAFE:").font = BOLD
        r += 1
        hdr(ws, r, 5)
        ws.cell(row=r, column=2, value="Periodo")
        ws.cell(row=r, column=3, value="Valore €")
        ws.cell(row=r, column=4, value="Giorni")
        ws.cell(row=r, column=5, value="IVAFE €")
        r += 1

        for start, end, bal, days, contrib in rw["periods"]:
            # Format dates nicely
            try:
                s = datetime.strptime(start, "%Y-%m-%d").strftime("%d/%m")
                e = datetime.strptime(end, "%Y-%m-%d").strftime("%d/%m")
                ws.cell(row=r, column=2, value=f"{s} → {e}").font = NORMAL
            except:
                ws.cell(row=r, column=2, value=f"{start} → {end}").font = NORMAL
            ws.cell(row=r, column=3, value=bal).number_format = '#,##0'
            ws.cell(row=r, column=4, value=days)
            ws.cell(row=r, column=5, value=contrib).number_format = EUR
            r += 1

        amber_row(ws, r, 5)
        ws.cell(row=r, column=2, value="TOTALE IVAFE")
        ws.cell(row=r, column=4, value=sum(p[3] for p in rw["periods"]))
        c = ws.cell(row=r, column=5, value=rw["ivafe"])
        c.number_format = EUR
        r += 2

    # ── VALUTA ESTERA / FOREX ──
    forex = data.get("forex", {})
    if forex.get("threshold_exceeded"):
        ws.cell(row=r, column=2, value="VALUTA ESTERA — Forex P&L (art. 67 c.1 lett. c-ter TUIR)").font = BOLD
        r += 1
        ws.cell(row=r, column=2, value="⚠️ Soglia €51.645,69 superata per ≥7gg lavorativi consecutivi").font = NORMAL
        r += 1
        ws.cell(row=r, column=2, value="Max saldo EUR equivalente:").font = NORMAL
        ws.cell(row=r, column=3, value=forex["max_eur"]).number_format = EUR
        r += 1
        ws.cell(row=r, column=2, value="Giorni lavorativi consecutivi:").font = NORMAL
        ws.cell(row=r, column=3, value=forex["max_consecutive_days"])
        r += 1
        ws.cell(row=r, column=2, value=f"Forex P&L ({method}):").font = BOLD
        c = eur_cell(ws, r, 3, forex["forex_pl"], bold=True)
        r += 1
        if forex.get("details"):
            ws.cell(row=r, column=2, value="Dettaglio operazioni forex:").font = BOLD
            r += 1
            hdr(ws, r, 7)
            ws.cell(row=r, column=2, value="Data Acquisto")
            ws.cell(row=r, column=3, value="Data Vendita")
            ws.cell(row=r, column=4, value="Importo USD")
            ws.cell(row=r, column=5, value="Tasso Open")
            ws.cell(row=r, column=6, value="Tasso Close")
            ws.cell(row=r, column=7, value="P&L EUR")  # colonna G, non H
            r += 1
            for do, dc, amt, ro, rc, pl in forex["details"]:
                ws.cell(row=r, column=2, value=do).font = NORMAL
                ws.cell(row=r, column=3, value=dc).font = NORMAL
                ws.cell(row=r, column=4, value=amt).number_format = USD
                ws.cell(row=r, column=5, value=ro).number_format = RATE
                ws.cell(row=r, column=6, value=rc).number_format = RATE
                eur_cell(ws, r, 7, pl)
                r += 1
            amber_row(ws, r, 7)
            ws.cell(row=r, column=2, value="TOTALE FOREX")
            eur_cell(ws, r, 7, forex["forex_pl"], bold=True)
            r += 1
        ws.cell(row=r, column=2,
                value="Nota: il forex P&L è incluso nel Quadro RT come reddito diverso").font = SMALL
        r += 2
    else:
        max_eur = forex.get("max_eur", 0)
        max_days = forex.get("max_consecutive_days", 0)
        ws.cell(row=r, column=2,
                value=f"Soglia valuta estera: max €{max_eur:,.2f} ({max_days}gg) < €51.645,69 → non superata").font = NORMAL
        r += 2

    # ── TOTALE IMPOSTE ──
    ws.cell(row=r, column=2, value=f"TOTALE IMPOSTE {anno}").font = BOLD
    r += 1
    hdr(ws, r, 5)
    ws.cell(row=r, column=2, value="Voce")
    ws.cell(row=r, column=3, value="Descrizione")
    ws.cell(row=r, column=5, value="Importo €")
    r += 1

    for code, desc, val in [("RT", "Plusvalenze 26%", rt["tax"]),
                             ("RM", "Dividendi + Interessi", rm["to_pay"]),
                             ("RW", "IVAFE 0,2%", rw["ivafe"])]:
        ws.cell(row=r, column=2, value=code).font = NORMAL
        ws.cell(row=r, column=3, value=desc).font = NORMAL
        ws.cell(row=r, column=5, value=val).number_format = EUR
        r += 1

    hdr(ws, r, 5)
    ws.cell(row=r, column=2, value="TOTALE DA VERSARE")
    c = ws.cell(row=r, column=5, value=data["total_tax"])
    c.number_format = EUR
    r += 2

    # ── CONFRONTO LIFO vs FIFO ──
    ws.cell(row=r, column=2, value="CONFRONTO LIFO vs FIFO").font = BOLD
    r += 1
    hdr(ws, r, 6)
    ws.cell(row=r, column=2, value="Descrizione")
    ws.cell(row=r, column=3, value="LIFO €")
    ws.cell(row=r, column=4, value="FIFO (IBKR) €")
    ws.cell(row=r, column=5, value="Differenza €")
    ws.cell(row=r, column=6, value="Note")
    r += 1

    # FIFO values from IBKR (placeholder — user can fill in)
    stock_net = rt["stock_plus"] + rt["stock_minus"]
    opt_net = rt["option_plus"] + rt["option_minus"]
    total_net = rt["total_gain"]

    ws.cell(row=r, column=2, value="Realizzato azioni").font = NORMAL
    ws.cell(row=r, column=3, value=stock_net).number_format = EUR
    ws.cell(row=r, column=4, value=0).number_format = EUR  # placeholder FIFO
    eur_cell(ws, r, 5, stock_net)  # diff = LIFO - FIFO
    r += 1

    ws.cell(row=r, column=2, value="Realizzato opzioni").font = NORMAL
    ws.cell(row=r, column=3, value=opt_net).number_format = EUR
    ws.cell(row=r, column=4, value=0).number_format = EUR
    eur_cell(ws, r, 5, opt_net)
    r += 1

    amber_row(ws, r, 6)
    ws.cell(row=r, column=2, value="TOTALE")
    ws.cell(row=r, column=3, value=total_net).number_format = EUR
    ws.cell(row=r, column=4, value=0).number_format = EUR
    eur_cell(ws, r, 5, total_net, bold=True)
    r += 1

    ws.cell(row=r, column=2, value="Imposta RT").font = NORMAL
    ws.cell(row=r, column=3, value=rt["tax"]).number_format = EUR
    ws.cell(row=r, column=4, value=0).number_format = EUR
    eur_cell(ws, r, 5, rt["tax"])
    ws.cell(row=r, column=6, value="risparmio LIFO").font = SMALL
    r += 2

    # ── DETTAGLIO AZIONI ──
    ws.cell(row=r, column=2, value="DETTAGLIO AZIONI (LIFO)").font = BOLD
    r += 1
    hdr(ws, r, 10)
    for ci, lbl in enumerate(["Simbolo", "Qtà", "Data Open", "Prezzo $", "Tasso €/$",
                               "Data Close", "Prezzo $", "Tasso €/$", "P/L €"], 2):
        ws.cell(row=r, column=ci, value=lbl)
    ws.cell(row=r, column=10, value="P/L €")  # col J
    r += 1

    for res in stock_results:
        ws.cell(row=r, column=2, value=res.symbol).font = NORMAL
        ws.cell(row=r, column=3, value=int(res.qty))
        try:
            ws.cell(row=r, column=4, value=datetime.strptime(res.open_date, "%Y-%m-%d").strftime("%d/%m/%y"))
        except:
            ws.cell(row=r, column=4, value=res.open_date)
        ws.cell(row=r, column=5, value=round(res.open_price_usd, 2)).number_format = '#,##0.00'
        ws.cell(row=r, column=6, value=round(res.open_rate, 4)).number_format = '0.0000'
        try:
            ws.cell(row=r, column=7, value=datetime.strptime(res.close_date, "%Y-%m-%d").strftime("%d/%m/%y"))
        except:
            ws.cell(row=r, column=7, value=res.close_date)
        ws.cell(row=r, column=8, value=round(res.close_price_usd, 2)).number_format = '#,##0.00'
        ws.cell(row=r, column=9, value=round(res.close_rate, 4)).number_format = '0.0000'
        c = ws.cell(row=r, column=10, value=round(res.gain_eur, 2))
        c.number_format = EUR
        c.fill = GREEN_BG if res.gain_eur >= 0 else RED_BG
        r += 1

    # Totale azioni
    stock_total = sum(x.gain_eur for x in stock_results)
    amber_row(ws, r, 10)
    ws.cell(row=r, column=2, value="TOTALE")
    c = ws.cell(row=r, column=10, value=stock_total)
    c.number_format = EUR
    c.fill = RED_BG if stock_total < 0 else GREEN_BG
    r += 2

    # ── OPZIONI PER SOTTOSTANTE ──
    ws.cell(row=r, column=2, value="OPZIONI PER SOTTOSTANTE (LIFO)").font = BOLD
    r += 1
    hdr(ws, r, 6)
    for ci, lbl in enumerate(["Sottostante", "N° Trade", "Plus €", "Minus €", "Netto €"], 2):
        ws.cell(row=r, column=ci, value=lbl)
    r += 1

    # Group options by underlying
    from collections import defaultdict as _dd
    opt_by_und = _dd(lambda: {"count": 0, "plus": 0.0, "minus": 0.0})
    for res in option_results:
        und = res.symbol.split()[0] if " " in res.symbol else res.symbol
        opt_by_und[und]["count"] += 1
        if res.gain_eur >= 0:
            opt_by_und[und]["plus"] += res.gain_eur
        else:
            opt_by_und[und]["minus"] += res.gain_eur

    for und in sorted(opt_by_und.keys()):
        d = opt_by_und[und]
        ws.cell(row=r, column=2, value=und).font = NORMAL
        ws.cell(row=r, column=3, value=d["count"])
        eur_cell(ws, r, 4, d["plus"])
        eur_cell(ws, r, 5, d["minus"]) if d["minus"] else ws.cell(row=r, column=5, value=0).number_format == EUR
        ws.cell(row=r, column=5, value=d["minus"] if d["minus"] else 0).number_format = EUR
        ws.cell(row=r, column=6, value=d["plus"] + d["minus"]).number_format = EUR
        r += 1

    # Totale opzioni
    amber_row(ws, r, 6)
    ws.cell(row=r, column=2, value="TOTALE")
    ws.cell(row=r, column=3, value=len(option_results))
    ws.cell(row=r, column=4, value=rt["option_plus"]).number_format = EUR
    ws.cell(row=r, column=5, value=rt["option_minus"]).number_format = EUR
    ws.cell(row=r, column=6, value=rt["option_plus"] + rt["option_minus"]).number_format = EUR
    r += 2

    # ── POSIZIONI APERTE ──
    if open_positions:
        ws.cell(row=r, column=2, value="POSIZIONI APERTE AL 31/12 (non tassate)").font = BOLD
        r += 1
        hdr(ws, r, 6)
        for ci, lbl in enumerate(["Simbolo", "Qtà", "Prezzo $", "Data", "Costo €"], 2):
            ws.cell(row=r, column=ci, value=lbl)
        r += 1
        for sym, lots_mult in sorted(open_positions.items()):
            for lot, mult in lots_mult:
                ws.cell(row=r, column=2, value=sym).font = NORMAL
                qty_str = f"{int(lot.quantity)}{'×' + str(mult) if mult > 1 else ''}"
                ws.cell(row=r, column=3, value=qty_str)
                ws.cell(row=r, column=4, value=f"${lot.price_usd:.2f}")
                ws.cell(row=r, column=5, value=lot.date)
                cost = lot.quantity * mult * lot.price_usd * lot.rate_eur
                ws.cell(row=r, column=6, value=f"€ {cost:,.0f}")
                r += 1
        r += 1

    # ── NOTE ──
    ws.cell(row=r, column=2, value="NOTE").font = BOLD
    r += 2
    for note in notes:
        ws.cell(row=r, column=2, value=note).font = NORMAL
        r += 1
    r += 2

    # Nota metodologica IVAFE
    ws.cell(row=r, column=2, value="NOTA METODOLOGICA — IVAFE con metodo analitico per periodi").font = BOLD
    r += 1
    for line in [
        "L'IVAFE è calcolata con il metodo analitico per periodi di versamento (art. 19 c.20 D.L. 201/2011, Circolare AdE 28/E del 02/07/2012).",
        "Con versamenti significativi durante l'anno, l'imposta si calcola per sotto-periodo: valore × 0,2% × giorni/365.",
        "Riferimenti: Art. 19 cc.18-22 D.L. 201/2011 · Circ. AdE 28/E 2012 · Istr. quadro RW",
    ]:
        ws.cell(row=r, column=2, value=line).font = NORMAL
        r += 1

    # ════════════════════════════════════════
    # FOGLIO 3: Transazioni
    # ════════════════════════════════════════
    ws2 = wb.create_sheet("Transazioni")
    ws2.sheet_properties.tabColor = "2E7D32"

    # Title rows
    ws2.cell(row=2, column=1, value="DETTAGLIO TRANSAZIONI").font = BOLD_14
    ws2.cell(row=3, column=1,
             value=f"Conto IBKR {config['account']} — {config['name']} — Periodo: {period_short}").font = NORMAL

    hdrs = ["N.", "Tipo", "Sottostante", "Dir.", "Q.tà", "Mult.",
            "Data Apertura", "Prezzo Apert. $", "Data Chiusura", "Prezzo Chius. $",
            "Corrisp. USD", "Costo USD", "Tasso BCE Apert.", "Tasso BCE Chius.",
            "Corrisp. EUR", "Costo EUR", "P/L EUR"]

    hdr_row = 5
    for i, h in enumerate(hdrs, 1):
        ws2.cell(row=hdr_row, column=i, value=h)
    hdr(ws2, hdr_row, len(hdrs))

    # Column widths
    col_widths = {1: 6, 2: 10, 3: 22, 4: 10, 5: 8, 6: 12,
                  7: 14, 8: 16, 9: 14, 10: 16, 11: 14, 12: 14,
                  13: 16, 14: 16, 15: 16, 16: 14, 17: 16}
    for ci, w in col_widths.items():
        ws2.column_dimensions[get_column_letter(ci)].width = w

    # Ordina per data chiusura
    results_sorted = sorted(results, key=lambda x: x.close_date)

    data_start = 6
    for idx, res in enumerate(results_sorted):
        row = data_start + idx
        tipo = "Azione" if res.asset_type == "Azioni" else "Opzione"

        ws2.cell(row=row, column=1, value=idx + 1)
        ws2.cell(row=row, column=2, value=tipo)
        ws2.cell(row=row, column=3, value=res.symbol)
        ws2.cell(row=row, column=4, value=res.direction.capitalize())
        ws2.cell(row=row, column=5, value=int(res.qty))
        ws2.cell(row=row, column=6, value=res.multiplier)

        # Dates as datetime
        try:
            ws2.cell(row=row, column=7, value=datetime.strptime(res.open_date, "%Y-%m-%d").date())
            ws2.cell(row=row, column=7).number_format = "dd/mm/yy"
        except:
            ws2.cell(row=row, column=7, value=res.open_date)

        ws2.cell(row=row, column=8, value=res.open_price_usd).number_format = '#,##0.00'

        try:
            ws2.cell(row=row, column=9, value=datetime.strptime(res.close_date, "%Y-%m-%d").date())
            ws2.cell(row=row, column=9).number_format = "dd/mm/yy"
        except:
            ws2.cell(row=row, column=9, value=res.close_date)

        ws2.cell(row=row, column=10, value=res.close_price_usd).number_format = '#,##0.00'

        # USD amounts
        ws2.cell(row=row, column=11, value=res.proceeds_eur / res.close_rate if res.close_rate else 0).number_format = '#,##0.00'
        ws2.cell(row=row, column=12, value=res.cost_eur / res.open_rate if res.open_rate else 0).number_format = '#,##0.00'

        # Rates
        ws2.cell(row=row, column=13, value=res.open_rate).number_format = RATE
        ws2.cell(row=row, column=14, value=res.close_rate).number_format = RATE

        # EUR
        ws2.cell(row=row, column=15, value=res.proceeds_eur).number_format = EUR
        ws2.cell(row=row, column=16, value=res.cost_eur).number_format = EUR
        c = ws2.cell(row=row, column=17, value=res.gain_eur)
        c.number_format = EUR
        c.fill = GREEN_BG if res.gain_eur >= 0 else RED_BG

    # Totale con formule SUM
    tot_row = data_start + len(results_sorted)
    ws2.cell(row=tot_row, column=1, value="TOTALE").font = BOLD
    last_data = data_start + len(results_sorted) - 1
    for col_letter, ci in [("K", 11), ("L", 12), ("O", 15), ("P", 16), ("Q", 17)]:
        c = ws2.cell(row=tot_row, column=ci,
                     value=f"=SUM({col_letter}{data_start}:{col_letter}{last_data})")
        c.number_format = EUR
        c.font = BOLD

    # ════════════════════════════════════════
    # FOGLIO 4: Tassi BCE
    # ════════════════════════════════════════
    ws3 = wb.create_sheet("Tassi BCE")
    ws3.sheet_properties.tabColor = "E65100"
    ws3.column_dimensions["A"].width = 15
    ws3.column_dimensions["B"].width = 18
    ws3.column_dimensions["C"].width = 50

    ws3.cell(row=2, column=1, value="TASSI DI CAMBIO BCE EUR/USD").font = BOLD_14
    ws3.cell(row=3, column=1,
             value="Tassi di cambio di riferimento dell'euro — Banca Centrale Europea").font = NORMAL

    hdr(ws3, 5, 3)
    ws3.cell(row=5, column=1, value="Data")
    ws3.cell(row=5, column=2, value="Tasso EUR/USD")
    ws3.cell(row=5, column=3, value="Note")

    for idx, (dt, rate) in enumerate(sorted(rates.items())):
        row = 6 + idx
        try:
            ws3.cell(row=row, column=1, value=datetime.strptime(dt, "%Y-%m-%d").date())
            ws3.cell(row=row, column=1).number_format = "dd/mm/yyyy"
        except:
            ws3.cell(row=row, column=1, value=dt)
        ws3.cell(row=row, column=2, value=rate).number_format = RATE

    nr = 6 + len(rates) + 1
    ws3.cell(row=nr, column=1, value="Fonte:").font = BOLD
    ws3.cell(row=nr, column=2, value="Banca Centrale Europea — Tassi di cambio di riferimento dell'euro").font = NORMAL
    ws3.cell(row=nr + 1, column=1, value="API:").font = BOLD
    ws3.cell(row=nr + 1, column=2,
             value="https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A").font = NORMAL
    ws3.cell(row=nr + 2, column=1, value="Portale:").font = BOLD
    ws3.cell(row=nr + 2, column=2,
             value="https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/").font = NORMAL
    ws3.cell(row=nr + 3, column=1, value="Nota:").font = BOLD
    ws3.cell(row=nr + 3, column=2,
             value="Tasso = quanti EUR per 1 USD. Weekend/festivi: usato ultimo giorno lavorativo precedente.").font = NORMAL

    wb.save(output_file)
    print(f"\n✅ XLSX salvato: {output_file}")
    print(f"   Fogli: Copertina, Riepilogo Fiscale, Transazioni ({len(results)}), Tassi BCE ({len(rates)})")


# ══════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Calcolo tasse italiane per conti Interactive Brokers",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Esempi:
  %(prog)s --csv statement.csv --anno 2025
  %(prog)s --csv statement.csv --anno 2025 --metodo fifo
  %(prog)s --csv statement.csv --anno 2025 --nome "Mario Rossi" --cf RSSMRA80A01H501Z --conto U1234567
  %(prog)s --csv statement.csv --anno 2025 --xlsx tasse_2025.xlsx --txt risultati.txt

Riferimenti normativi:
  RT: Art. 67 TUIR (plusvalenze), Art. 68 TUIR (calcolo, commissioni, tassi cambio)
  RM: Art. 44 TUIR (redditi di capitale)
  RW: D.L. 167/1990, IVAFE: Art. 19 c.18-22 D.L. 201/2011, Circ. AdE 28/E 2012
        """)

    parser.add_argument("--csv", required=True, help="Activity Statement IBKR (CSV)")
    parser.add_argument("--anno", type=int, required=True, help="Anno fiscale (es. 2025)")
    parser.add_argument("--metodo", choices=["lifo", "fifo"], default="lifo",
                        help="Metodo di calcolo (default: lifo)")
    parser.add_argument("--nome", default="NOME COGNOME", help="Nome e cognome contribuente")
    parser.add_argument("--cf", default="XXXXXXXXXXXXXXXX", help="Codice fiscale")
    parser.add_argument("--conto", default="UXXXXXXX", help="Numero conto IBKR")
    parser.add_argument("--xlsx", help="Output file XLSX (default: tasse_<anno>.xlsx)")
    parser.add_argument("--txt", help="Output file TXT con riepilogo testuale")
    parser.add_argument("--no-xlsx", action="store_true", help="Non generare XLSX")
    parser.add_argument("--minusvalenze", type=float, default=0,
                        help="Minusvalenze totali anni precedenti (EUR). Usa --minus-anno per dettaglio.")
    parser.add_argument("--minus-anno", action="append", metavar="ANNO:IMPORTO",
                        help="Minusvalenze per anno (es: --minus-anno 2021:86907 --minus-anno 2022:5000)")

    args = parser.parse_args()

    if not os.path.exists(args.csv):
        print(f"❌ File non trovato: {args.csv}")
        sys.exit(1)

    config = {
        "name": args.nome,
        "cf": args.cf,
        "account": args.conto,
    }

    print("=" * 60)
    print(f"  TASSE IBKR — {args.anno} — Metodo {args.metodo.upper()}")
    print(f"  {config['name']} · {config['account']}")
    print("=" * 60)

    # Parse minusvalenze per anno
    minus_by_year = None
    if args.minus_anno:
        minus_by_year = {}
        for entry in args.minus_anno:
            y_str, amt_str = entry.split(":")
            minus_by_year[int(y_str)] = float(amt_str)
    elif args.minusvalenze > 0:
        minus_by_year = {args.anno - 1: args.minusvalenze}

    data = run_calculation(args.csv, args.anno, args.metodo,
                           minusvalenze_pregresse=args.minusvalenze,
                           minus_by_year=minus_by_year)

    # Output testo
    txt_file = args.txt
    if not txt_file and not args.xlsx and args.no_xlsx:
        txt_file = os.path.join(os.path.dirname(args.csv), f"tasse_{args.anno}.txt")
    output_text(data, config, txt_file)

    # Output XLSX
    if not args.no_xlsx:
        xlsx_file = args.xlsx or os.path.join(os.path.dirname(args.csv) or ".",
                                               f"tasse_{args.anno}.xlsx")
        output_xlsx(data, config, xlsx_file)


if __name__ == "__main__":
    main()
