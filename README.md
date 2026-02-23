# 🧾 Tasse IBKR

Calcolo tasse italiane per conti **Interactive Brokers** — alternativa gratuita a TasseTrading (~€200-400/anno).

## Cosa fa

Partendo dall'**Activity Statement** CSV di IBKR, calcola:

- **Quadro RT** — Plusvalenze/minusvalenze su azioni e opzioni (26%)
- **Quadro RM** — Dividendi e interessi con crediti d'imposta (26%)
- **Quadro RW** — Monitoraggio fiscale + IVAFE (0,2%) con metodo analitico per periodi

Output: **file XLSX** con 3 fogli (Riepilogo, Transazioni, Tassi BCE) + riepilogo testuale.

## Uso

```bash
# Minimo
python3 tasse_ibkr.py --csv activity_statement.csv --anno 2025

# Completo
python3 tasse_ibkr.py --csv statement.csv --anno 2025 \
  --nome "Mario Rossi" --cf RSSMRA80A01H501Z --conto U1234567

# FIFO invece di LIFO
python3 tasse_ibkr.py --csv statement.csv --anno 2025 --metodo fifo

# Solo testo, senza XLSX
python3 tasse_ibkr.py --csv statement.csv --anno 2025 --no-xlsx --txt risultati.txt
```

### Parametri

| Flag | Default | Descrizione |
|------|---------|-------------|
| `--csv` | (obbligatorio) | Activity Statement IBKR in formato CSV |
| `--anno` | (obbligatorio) | Anno fiscale |
| `--metodo` | `lifo` | `lifo` (default TUIR) o `fifo` |
| `--nome` | NOME COGNOME | Nome e cognome contribuente |
| `--cf` | XXXXXXXXXXXXXXXX | Codice fiscale |
| `--conto` | UXXXXXXX | Numero conto IBKR |
| `--xlsx` | `tasse_<anno>.xlsx` | Path output XLSX |
| `--txt` | (opzionale) | Path output riepilogo testuale |
| `--no-xlsx` | false | Non generare XLSX |
| `--minusvalenze` | 0 | Minusvalenze anni precedenti da compensare (EUR) |

## Requisiti

```bash
pip install openpyxl
```

Python 3.8+. Nessun altro requisito.

## Output XLSX

### Foglio 1: Riepilogo Fiscale
Quadri RT, RM, RW con totale imposte, dettaglio periodi IVAFE, note metodologiche e riferimenti normativi.

### Foglio 2: Transazioni
Ogni operazione LIFO/FIFO con: simbolo, direzione, date apertura/chiusura, prezzi USD, commissioni, tassi BCE, corrispettivo/costo/P&L in EUR.

### Foglio 3: Tassi BCE
Tutti i tassi giornalieri EUR/USD dell'anno, scaricati automaticamente dalla BCE (ECB Statistical Data Warehouse).

## Come ottenere il CSV da IBKR

1. Accedi a **IBKR Client Portal** → Performance & Reports → Statements
2. Seleziona **Activity Statement** → periodo **Annual** → anno desiderato
3. Formato: **CSV**
4. Scarica e passa il file con `--csv`

## Metodologia

### Metodo di calcolo
- **LIFO** (Last In, First Out) — default TUIR art. 67
- **FIFO** (First In, First Out) — usato da IBKR nei report
- La scelta è irrevocabile per l'anno fiscale

### Tassi di cambio
- **BCE giornalieri** per ogni transazione (art. 68 TUIR)
- Scaricati automaticamente e cachati in `ecb_rates_<anno>.json`
- Se giorno festivo, usa l'ultimo giorno lavorativo precedente

### IVAFE — Metodo analitico per periodi
Quando ci sono versamenti/prelievi durante l'anno, l'IVAFE viene calcolata per sotto-periodo:
`valore × 0,2% × giorni/365`

Più accurato del metodo semplificato (NAV finale × giorni totali), specialmente con depositi significativi a fine anno.

**Riferimenti:** Art. 19 c.20 D.L. 201/2011, Circolare AdE 28/E del 02/07/2012.

### Commissioni
Dedotte automaticamente dai corrispettivi/costi (art. 68 TUIR).

### Operazioni gestite
- ✅ Azioni (long e short)
- ✅ Opzioni (apertura, chiusura, scadenza, assegnazione)
- ✅ Futures (con moltiplicatori per contratto: ES, NQ, CL, GC, FDAX, ecc.)
- ✅ Forex P&L da trading
- ✅ Forex da detenzione valuta (soglia €51.645,69 / 7gg lavorativi)
- ✅ Dividendi con ritenute estere e crediti d'imposta
- ✅ Interessi (credito e debito)
- ✅ Minusvalenze anni precedenti (`--minusvalenze`, riportabili max 4 anni)

## Riferimenti normativi

| Quadro | Normativa |
|--------|-----------|
| RT | Art. 67-68 TUIR (plusvalenze, calcolo, commissioni, tassi cambio) |
| RM | Art. 44 TUIR (redditi di capitale) |
| RW | D.L. 167/1990 (monitoraggio), Art. 19 c.18-22 D.L. 201/2011 (IVAFE) |
| IVAFE | Circ. AdE 28/E 02/07/2012 (metodo analitico) |

## Scadenze tipiche (redditi anno X)

- **30 giugno X+1**: primo pagamento (40% se > €257,52)
- **31 ottobre X+1**: invio dichiarazione
- **30 novembre X+1**: secondo pagamento (60%)

## ⚠️ Disclaimer

Calcoli indicativi. Verificare sempre con un commercialista prima di presentare la dichiarazione.

## Struttura file

```
tasse_ibkr.py          # CLI principale (calcolo + XLSX)
ecb_rates_YYYY.json    # Cache tassi BCE (generato automaticamente)
tasse_YYYY.xlsx        # Output (generato)
```

## Licenza

Uso personale. Non è consulenza fiscale.
