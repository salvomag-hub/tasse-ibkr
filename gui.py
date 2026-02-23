#!/usr/bin/env python3
"""
TasseIBKR — GUI wrapper con pywebview.
Interfaccia web-based nativa per il calcolo tasse IBKR.
"""
import json
import os
import sys
import threading
import tempfile
import webview

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

HTML = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>TasseIBKR</title>
<style>
  @keyframes gridMove {
    0% { transform: perspective(500px) rotateX(60deg) translateY(0); }
    100% { transform: perspective(500px) rotateX(60deg) translateY(40px); }
  }
  @keyframes pulse {
    0%, 100% { opacity: 0.6; }
    50% { opacity: 1; }
  }
  @keyframes slideUp {
    from { opacity: 0; transform: translateY(20px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes scanline {
    0% { top: -5%; }
    100% { top: 105%; }
  }
  @keyframes glow {
    0%, 100% { box-shadow: 0 0 5px rgba(0,240,255,0.1); }
    50% { box-shadow: 0 0 20px rgba(0,240,255,0.15), 0 0 40px rgba(0,240,255,0.05); }
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", sans-serif;
    background: #0a0e1a;
    color: #c8d6e5;
    min-height: 100vh;
    overflow-x: hidden;
    position: relative;
  }

  /* Animated grid background */
  .bg-grid {
    position: fixed;
    top: -50%;
    left: -10%;
    width: 120%;
    height: 200%;
    background-image:
      linear-gradient(rgba(0,240,255,0.03) 1px, transparent 1px),
      linear-gradient(90deg, rgba(0,240,255,0.03) 1px, transparent 1px);
    background-size: 40px 40px;
    animation: gridMove 8s linear infinite;
    z-index: 0;
    pointer-events: none;
  }

  /* Scanline effect */
  .scanline {
    position: fixed;
    top: 0;
    left: 0;
    width: 100%;
    height: 3px;
    background: linear-gradient(90deg, transparent, rgba(0,240,255,0.08), transparent);
    animation: scanline 4s linear infinite;
    z-index: 1;
    pointer-events: none;
  }

  /* Gradient orbs */
  .orb {
    position: fixed;
    border-radius: 50%;
    filter: blur(80px);
    z-index: 0;
    pointer-events: none;
  }
  .orb-1 { width: 300px; height: 300px; background: rgba(0,150,255,0.08); top: -50px; right: -50px; }
  .orb-2 { width: 250px; height: 250px; background: rgba(0,255,200,0.05); bottom: 50px; left: -50px; }
  .orb-3 { width: 200px; height: 200px; background: rgba(120,0,255,0.06); top: 40%; left: 60%; }

  .container {
    position: relative;
    z-index: 2;
    max-width: 680px;
    margin: 0 auto;
    padding: 35px 30px;
  }

  /* Header */
  .header {
    text-align: center;
    margin-bottom: 32px;
    animation: slideUp 0.6s ease-out;
  }
  .header .icon-row {
    font-size: 18px;
    color: rgba(0,240,255,0.4);
    letter-spacing: 12px;
    margin-bottom: 12px;
  }
  h1 {
    font-size: 36px;
    font-weight: 800;
    letter-spacing: -0.5px;
    background: linear-gradient(135deg, #fff 0%, #00f0ff 50%, #0080ff 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    background-clip: text;
  }
  .version {
    display: inline-block;
    margin-top: 8px;
    font-size: 11px;
    color: rgba(0,240,255,0.5);
    border: 1px solid rgba(0,240,255,0.15);
    padding: 2px 10px;
    border-radius: 20px;
    letter-spacing: 2px;
    text-transform: uppercase;
  }
  .subtitle {
    color: #8898a8;
    font-size: 13px;
    margin-top: 10px;
    letter-spacing: 0.5px;
  }

  /* Cards */
  .card {
    background: rgba(12,18,35,0.8);
    border: 1px solid rgba(0,240,255,0.08);
    border-radius: 16px;
    padding: 24px;
    margin-bottom: 18px;
    backdrop-filter: blur(20px);
    animation: glow 4s ease-in-out infinite, slideUp 0.6s ease-out;
    transition: border-color 0.3s;
  }
  .card:hover {
    border-color: rgba(0,240,255,0.2);
  }
  .card-title {
    font-size: 11px;
    font-weight: 700;
    color: rgba(0,240,255,0.5);
    letter-spacing: 2px;
    text-transform: uppercase;
    margin-bottom: 16px;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .card-title::before {
    content: '';
    display: inline-block;
    width: 8px;
    height: 8px;
    background: rgba(0,240,255,0.4);
    border-radius: 2px;
  }

  label {
    display: block;
    font-size: 11px;
    font-weight: 600;
    color: #90a4b8;
    margin-bottom: 6px;
    text-transform: uppercase;
    letter-spacing: 1.5px;
  }

  input, select {
    width: 100%;
    padding: 11px 14px;
    background: rgba(0,240,255,0.03);
    border: 1px solid rgba(0,240,255,0.1);
    border-radius: 10px;
    color: #e0eaff;
    font-size: 14px;
    font-family: "SF Mono", "Fira Code", monospace;
    margin-bottom: 14px;
    outline: none;
    transition: all 0.3s;
  }
  input:focus, select:focus {
    border-color: rgba(0,240,255,0.4);
    background: rgba(0,240,255,0.06);
    box-shadow: 0 0 15px rgba(0,240,255,0.08);
  }
  input::placeholder { color: #4a6080; }
  select { cursor: pointer; -webkit-appearance: none; }
  select option { background: #0a0e1a; color: #e0eaff; }

  .row { display: flex; gap: 14px; }
  .row > div { flex: 1; }

  /* Drop zone */
  .drop-zone {
    border: 1px dashed rgba(0,240,255,0.15);
    border-radius: 14px;
    padding: 35px 20px;
    text-align: center;
    cursor: pointer;
    transition: all 0.4s;
    position: relative;
    overflow: hidden;
  }
  .drop-zone::before {
    content: '';
    position: absolute;
    top: 0; left: -100%;
    width: 100%; height: 100%;
    background: linear-gradient(90deg, transparent, rgba(0,240,255,0.03), transparent);
    transition: left 0.5s;
  }
  .drop-zone:hover::before { left: 100%; }
  .drop-zone:hover, .drop-zone.active {
    border-color: rgba(0,240,255,0.4);
    background: rgba(0,240,255,0.04);
  }
  .drop-zone .icon {
    font-size: 32px;
    margin-bottom: 8px;
    filter: grayscale(0.5);
  }
  .drop-zone.active .icon { filter: none; }
  .drop-zone .text { color: #8898a8; font-size: 13px; }
  .drop-zone .filename {
    color: #00f0ff;
    font-size: 14px;
    font-weight: 600;
    margin-top: 8px;
    font-family: "SF Mono", monospace;
  }

  /* Button */
  .btn {
    width: 100%;
    padding: 15px;
    background: linear-gradient(135deg, rgba(0,240,255,0.15), rgba(0,120,255,0.2));
    color: #00f0ff;
    border: 1px solid rgba(0,240,255,0.25);
    border-radius: 12px;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
    transition: all 0.3s;
    text-transform: uppercase;
    letter-spacing: 3px;
    position: relative;
    overflow: hidden;
  }
  .btn::before {
    content: '';
    position: absolute;
    top: 0; left: -100%;
    width: 100%; height: 100%;
    background: linear-gradient(90deg, transparent, rgba(0,240,255,0.1), transparent);
    transition: left 0.4s;
  }
  .btn:hover::before { left: 100%; }
  .btn:hover {
    background: linear-gradient(135deg, rgba(0,240,255,0.25), rgba(0,120,255,0.3));
    box-shadow: 0 0 30px rgba(0,240,255,0.15), inset 0 0 30px rgba(0,240,255,0.05);
    transform: translateY(-1px);
  }
  .btn:disabled {
    opacity: 0.3;
    cursor: not-allowed;
    transform: none;
  }
  .btn:disabled:hover { box-shadow: none; }
  .btn:disabled::before { display: none; }

  /* Status */
  #status {
    margin-top: 18px;
    padding: 16px 20px;
    border-radius: 12px;
    display: none;
    font-size: 13px;
    line-height: 1.7;
    font-family: "SF Mono", monospace;
  }
  #status.success {
    display: block;
    background: rgba(0,255,136,0.06);
    border: 1px solid rgba(0,255,136,0.15);
    color: #00ff88;
  }
  #status.error {
    display: block;
    background: rgba(255,50,50,0.06);
    border: 1px solid rgba(255,50,50,0.15);
    color: #ff6b6b;
  }
  #status.running {
    display: block;
    background: rgba(0,240,255,0.06);
    border: 1px solid rgba(0,240,255,0.15);
    color: #00f0ff;
    animation: pulse 2s ease-in-out infinite;
  }

  /* Results */
  .result-box {
    margin-top: 14px;
    padding: 20px;
    background: rgba(0,240,255,0.02);
    border: 1px solid rgba(0,240,255,0.06);
    border-radius: 12px;
    font-family: "SF Mono", "Fira Code", monospace;
    font-size: 11px;
    line-height: 1.6;
    color: #7a8a9a;
    white-space: pre-wrap;
    display: none;
    max-height: 350px;
    overflow-y: auto;
  }
  .result-box::-webkit-scrollbar { width: 4px; }
  .result-box::-webkit-scrollbar-track { background: transparent; }
  .result-box::-webkit-scrollbar-thumb { background: rgba(0,240,255,0.2); border-radius: 2px; }

  .footer {
    text-align: center;
    color: #5a6a7a;
    font-size: 11px;
    margin-top: 24px;
    letter-spacing: 0.5px;
  }
  .footer a { color: rgba(0,240,255,0.4); text-decoration: none; }

  /* Instructions */
  .instructions {
    background: rgba(0,240,255,0.03);
    border: 1px solid rgba(0,240,255,0.08);
    border-radius: 14px;
    padding: 20px 24px;
    margin-bottom: 18px;
    animation: slideUp 0.6s ease-out;
  }
  .instructions h3 {
    font-size: 12px;
    font-weight: 700;
    color: #00f0ff;
    letter-spacing: 2px;
    text-transform: uppercase;
    margin-bottom: 14px;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .instructions h3::before {
    content: 'ℹ';
    font-size: 14px;
  }
  .instructions ol {
    color: #a0b0c0;
    font-size: 13px;
    line-height: 2;
    padding-left: 20px;
  }
  .instructions li { margin-bottom: 2px; }
  .instructions .highlight {
    color: #00f0ff;
    font-weight: 600;
  }
  .instructions .warn {
    color: #ffb74d;
    font-weight: 600;
  }
</style>
</head>
<body>

<div class="bg-grid"></div>
<div class="scanline"></div>
<div class="orb orb-1"></div>
<div class="orb orb-2"></div>
<div class="orb orb-3"></div>

<div class="container">
  <div class="header">
    <div class="icon-row">◆ ◆ ◆</div>
    <h1>TASSE IBKR</h1>
    <span class="version">Dichiarazione Redditi</span>
    <p class="subtitle">Calcolo automatico imposte per conti Interactive Brokers</p>
  </div>

  <div class="instructions">
    <h3>Come ottenere il file CSV</h3>
    <ol>
      <li>Accedi al <span class="highlight">Portale Client IBKR</span> → Prestazioni e Report → Estratti Conto</li>
      <li>Seleziona <span class="highlight">Estratto Conto Attività</span></li>
      <li>Periodo: dal <span class="warn">1 gennaio</span> al <span class="warn">31 dicembre</span> dell'anno fiscale</li>
      <li>Formato: <span class="highlight">CSV</span></li>
      <li>Clicca <span class="highlight">Esegui</span> e scarica il file</li>
    </ol>
  </div>

  <div class="card" style="animation-delay: 0.1s">
    <div class="card-title">Dati di Input</div>
    <label>Activity Statement CSV</label>
    <div class="drop-zone" id="dropZone" onclick="selectFile()">
      <div class="icon">⬡</div>
      <div class="text">Seleziona il file CSV esportato da IBKR</div>
      <div class="filename" id="fileName"></div>
    </div>
  </div>

  <div class="card" style="animation-delay: 0.2s">
    <div class="card-title">Parametri Fiscali</div>
    <div class="row">
      <div>
        <label>Anno Fiscale</label>
        <input type="number" id="anno" value="2025" min="2020" max="2030">
      </div>
      <div>
        <label>Metodo Calcolo</label>
        <select id="metodo">
          <option value="lifo" selected>LIFO — Default TUIR</option>
          <option value="fifo">FIFO</option>
        </select>
      </div>
    </div>
  </div>

  <div class="card" style="animation-delay: 0.3s">
    <div class="card-title">Dati Contribuente</div>
    <div class="row">
      <div>
        <label>Nome e Cognome</label>
        <input type="text" id="nome" placeholder="Mario Rossi">
      </div>
      <div>
        <label>Codice Fiscale</label>
        <input type="text" id="cf" placeholder="RSSMRA80A01H501Z" maxlength="16" style="text-transform:uppercase">
      </div>
    </div>
    <div class="row">
      <div>
        <label>Conto IBKR</label>
        <input type="text" id="conto" placeholder="U1234567" style="text-transform:uppercase">
      </div>
      <div>
        <label>Output File</label>
        <input type="text" id="output" placeholder="tasse_2025.xlsx">
      </div>
    </div>
    <div class="card-title" style="margin-top:8px">Minusvalenze Pregresse <span style="color:#5a6a7a;font-weight:400;font-size:10px;text-transform:none;letter-spacing:0">(facoltativo)</span></div>
    <p style="color:#8898a8;font-size:12px;margin-bottom:12px;line-height:1.6">
      Se hai minusvalenze da anni precedenti, puoi <span style="color:#00f0ff">importare il PDF</span> del Quadro RT
      dall'ultima dichiarazione (i valori verranno estratti automaticamente),
      oppure inserire l'importo <span style="color:#00f0ff">manualmente</span> nel campo sottostante.
    </p>
    <div class="drop-zone" id="dropZonePdf" onclick="selectPdf()" style="padding:18px 16px;margin-bottom:14px">
      <div class="icon" style="font-size:24px">📄</div>
      <div class="text" style="font-size:12px">Importa PDF Quadro RT — estrae automaticamente le minusvalenze dalla Sez. VII</div>
      <div class="filename" id="pdfFileName"></div>
      <div id="pdfStatus" style="font-size:11px;margin-top:6px;color:#5a6a7a"></div>
    </div>
    <div class="row">
      <div>
        <label>Totale Minusvalenze €</label>
        <input type="number" id="minusvalenze" placeholder="0.00" step="0.01" min="0" value="0">
      </div>
      <div style="display:flex;align-items:end;padding-bottom:14px">
        <span style="color:#5a6a7a;font-size:12px">Art. 68 c.5 TUIR — compensabili entro 4 anni</span>
      </div>
    </div>
    <div id="minusDetail" style="display:none;margin-bottom:14px;padding:12px 16px;background:rgba(0,240,255,0.03);border:1px solid rgba(0,240,255,0.08);border-radius:10px;font-family:'SF Mono',monospace;font-size:11px;color:#8898a8;line-height:1.8"></div>
  </div>

  <button class="btn" id="calcBtn" onclick="calculate()" disabled>▶ &nbsp; Elabora Dichiarazione</button>

  <div id="status"></div>
  <div class="result-box" id="results"></div>

  <p class="footer">
    Art. 67-68 TUIR · D.L. 201/2011 · Circ. AdE 28/E 2012<br>
    Calcoli indicativi — verificare con commercialista
  </p>
</div>

<script>
let csvPath = null;
let minusByYear = {};  // {anno: importo} dal PDF

function selectFile() {
  pywebview.api.select_csv().then(path => {
    if (path) {
      csvPath = path;
      document.getElementById('fileName').textContent = path.split('/').pop();
      document.getElementById('dropZone').classList.add('active');
      document.getElementById('calcBtn').disabled = false;
    }
  });
}

function selectPdf() {
  pywebview.api.select_pdf().then(result => {
    if (!result) return;
    document.getElementById('pdfFileName').textContent = result.filename || '';
    if (result.codice_fiscale) document.getElementById('cf').value = result.codice_fiscale;
    if (result.soggetto) document.getElementById('nome').value = result.soggetto;

    if (result.error && result.totale === 0) {
      document.getElementById('dropZonePdf').classList.add('active');
      document.getElementById('pdfStatus').innerHTML = '<span style="color:#ffb74d">⚠ ' + result.error + '</span>';
      minusByYear = {};
      return;
    }

    document.getElementById('dropZonePdf').classList.add('active');
    minusByYear = result.minus_by_year || {};
    document.getElementById('minusvalenze').value = result.totale.toFixed(2);

    let detail = '';
    const sorted = Object.entries(minusByYear).sort((a,b) => parseInt(a[0]) - parseInt(b[0]));
    for (const [year, amt] of sorted) {
      if (amt > 0) detail += '<span style="color:#00f0ff">Anno ' + year + '</span>: €' + amt.toLocaleString('it-IT', {minimumFractionDigits:2}) + '<br>';
    }
    if (detail) {
      document.getElementById('minusDetail').innerHTML = detail;
      document.getElementById('minusDetail').style.display = 'block';
    }
    let statusMsg = '✓ Estratte minusvalenze: €' + result.totale.toLocaleString('it-IT', {minimumFractionDigits:2});
    if (result.anno_imposta) statusMsg += ' — Dichiarazione ' + result.anno_imposta;
    document.getElementById('pdfStatus').innerHTML = '<span style="color:#00ff88">' + statusMsg + '</span>';
  });
}

function setStatus(msg, cls) {
  const el = document.getElementById('status');
  el.className = cls;
  el.innerHTML = msg;
}

function calculate() {
  if (!csvPath) return;
  
  const params = {
    csv: csvPath,
    anno: parseInt(document.getElementById('anno').value),
    metodo: document.getElementById('metodo').value,
    nome: document.getElementById('nome').value || 'NOME COGNOME',
    cf: (document.getElementById('cf').value || 'XXXXXXXXXXXXXXXX').toUpperCase(),
    conto: (document.getElementById('conto').value || 'UXXXXXXX').toUpperCase(),
    output: document.getElementById('output').value || '',
    minusvalenze: parseFloat(document.getElementById('minusvalenze').value) || 0,
    minus_by_year: Object.keys(minusByYear).length > 0 ? minusByYear : null,
  };
  
  document.getElementById('calcBtn').disabled = true;
  setStatus('⏳ Calcolo in corso... scaricamento tassi BCE e elaborazione transazioni', 'running');
  document.getElementById('results').style.display = 'none';
  
  pywebview.api.run_calculation(params).then(result => {
    document.getElementById('calcBtn').disabled = false;
    if (result.error) {
      setStatus('❌ ' + result.error, 'error');
    } else {
      setStatus('✅ Calcolo completato! File salvato in:<br><b>' + result.xlsx_path + '</b>', 'success');
      document.getElementById('results').style.display = 'block';
      document.getElementById('results').textContent = result.summary;
    }
  }).catch(err => {
    document.getElementById('calcBtn').disabled = false;
    setStatus('❌ Errore: ' + err, 'error');
  });
}
</script>
</body>
</html>
"""


class Api:
    def __init__(self, window):
        self._window = window

    def select_pdf(self):
        result = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=('PDF Files (*.pdf)', 'All Files (*.*)'),
        )
        if not result or len(result) == 0:
            return None
        pdf_path = result[0]
        try:
            return self._parse_quadro_rt(pdf_path)
        except Exception as e:
            return {'error': f'Errore parsing PDF: {e}'}

    def _parse_quadro_rt(self, pdf_path):
        """Parse Quadro RT from Modello Redditi PF PDF (AdE format).
        Extracts minusvalenze from Sezione VII (RT101-RT105).
        
        Sezione VII structure (Modello 2025, periodo 2024):
          RT101 SEZ. I  — 5 columns: anno n-4, n-3, n-2, n-1, n
          RT102 SEZ. II — idem (partecipazioni non qualificate, 26%)
          RT103 SEZ. III
          RT104 SEZ. IV  
          RT105 SEZ. V
        
        Each row has amounts for 5 years. We sum all non-zero values.
        Also extracts header info (anno, CF, soggetto) and Sez II-A data.
        """
        import pdfplumber
        import re

        all_text = ''
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ''
                all_text += text + '\n'

        # Extract metadata
        anno_match = re.search(r"PERIODO D'IMPOSTA\s+(\d{4})", all_text)
        anno_imposta = int(anno_match.group(1)) if anno_match else None
        
        cf_match = re.search(r'Utente:\s*([A-Z0-9]{16})', all_text)
        codice_fiscale = cf_match.group(1) if cf_match else None

        soggetto_match = re.search(r'Soggetto:\s*(.+?)\s*\(', all_text)
        soggetto = soggetto_match.group(1).strip() if soggetto_match else None

        # Parse Sezione VII: RT101-RT105
        # Each line: RT10X SEZ. Y  val1 val2 val3 val4 val5
        # Values are Italian format: 86.907,00 or ,00 (zero)
        dettaglio = {}
        
        # Determine year columns based on anno_imposta
        if anno_imposta:
            years = [anno_imposta - 4, anno_imposta - 3, anno_imposta - 2,
                     anno_imposta - 1, anno_imposta]
        else:
            years = [2020, 2021, 2022, 2023, 2024]

        sez_names = {
            'RT101': 'Sez. I (20%)',
            'RT102': 'Sez. II (26%)',
            'RT103': 'Sez. III (qualificate)',
            'RT104': 'Sez. IV',
            'RT105': 'Sez. V (cripto)',
        }

        # Extract amounts from RT101-RT105 lines
        # Pattern: RT10X followed by SEZ info, then Italian-format numbers
        # AdE format: amounts like "86.907,00" or ",00" (zero)
        # Pattern captures both forms
        amount_pattern = r'(\d{1,3}(?:\.\d{3})*,\d{2}|,\d{2})'
        
        for rt_code, sez_label in sez_names.items():
            rt_pattern = rf'{rt_code}\s*SEZ'
            rt_match = re.search(rt_pattern, all_text)
            if not rt_match:
                continue
            
            start = rt_match.start()
            next_rt = re.search(r'RT\d{3}', all_text[start + 5:])
            end = start + 5 + next_rt.start() if next_rt else start + 500
            line_text = all_text[start:end]
            
            amounts = re.findall(amount_pattern, line_text)
            
            for i, amt_str in enumerate(amounts):
                val = float(amt_str.replace('.', '').replace(',', '.'))
                if val > 0 and i < len(years):
                    year = years[i]
                    key = f'{sez_label} — anno {year}'
                    dettaglio[key] = val

        # Also extract Sezione II-A summary for reference
        extra_info = {}
        m_corr = re.search(r'RT11\s+.*?1\s+([\d.,]+),00\s+.*?2\s+([\d.,]+),00', all_text)
        if m_corr:
            try:
                corr = float(m_corr.group(1).replace('.', '').replace(',', '.'))
                costi = float(m_corr.group(2).replace('.', '').replace(',', '.'))
                extra_info['corrispettivi_sez_ii'] = corr
                extra_info['costi_sez_ii'] = costi
            except ValueError:
                pass

        # Check RT13 (eccedenza minusvalenze anni precedenti used in Sez II-A)
        m_rt13 = re.search(r'RT13\s+.*?([\d]{1,3}(?:\.\d{3})*),00', all_text)
        if m_rt13:
            try:
                val = float(m_rt13.group(1).replace('.', ''))
                if val > 0:
                    extra_info['rt13_minus_usate'] = val
            except ValueError:
                pass

        totale = sum(dettaglio.values())

        # If sezione VII parsing failed, fallback: look for amounts near "minusvalenz"
        if totale == 0:
            for m in re.finditer(
                r'(?:minus\w+|eccedenza)[^\d]{0,40}(\d{1,3}(?:\.\d{3})*,\d{2})',
                all_text, re.IGNORECASE
            ):
                val = float(m.group(1).replace('.', '').replace(',', '.'))
                if val > 0 and val != extra_info.get('rt13_minus_usate', 0):
                    dettaglio[f'Minusvalenza rilevata'] = (
                        dettaglio.get('Minusvalenza rilevata', 0) + val
                    )
            totale = sum(dettaglio.values())

        # Build minus_by_year: aggregate by year across all sections
        minus_by_year = {}
        for key, val in dettaglio.items():
            year_match = re.search(r'anno\s+(\d{4})', key)
            if year_match and val > 0:
                y = int(year_match.group(1))
                minus_by_year[y] = minus_by_year.get(y, 0) + val

        result = {
            'filename': os.path.basename(pdf_path),
            'totale': totale,
            'dettaglio': dettaglio,
            'minus_by_year': minus_by_year,
        }

        if anno_imposta:
            result['anno_imposta'] = anno_imposta
        if codice_fiscale:
            result['codice_fiscale'] = codice_fiscale
        if soggetto:
            result['soggetto'] = soggetto
        if extra_info:
            result['extra'] = extra_info

        if totale == 0:
            result['error'] = 'Nessuna minusvalenza residua trovata nel Quadro RT.'

        return result

    def select_csv(self):
        result = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=('CSV Files (*.csv)', 'All Files (*.*)'),
        )
        if result and len(result) > 0:
            return result[0]
        return None

    def run_calculation(self, params):
        try:
            from tasse_ibkr import run_calculation, output_xlsx, output_text

            csv_file = params['csv']
            anno = params['anno']
            metodo = params['metodo']

            if not os.path.exists(csv_file):
                return {'error': f'File non trovato: {csv_file}'}

            config = {
                'name': params['nome'],
                'cf': params['cf'],
                'account': params['conto'],
            }

            minusvalenze = float(params.get('minusvalenze', 0))
            minus_by_year = params.get('minus_by_year')
            if minus_by_year:
                # Convert string keys to int
                minus_by_year = {int(k): float(v) for k, v in minus_by_year.items() if float(v) > 0}
            elif minusvalenze > 0:
                # Manual input without year detail — assume all from current anno-1
                minus_by_year = {anno - 1: minusvalenze}

            data = run_calculation(csv_file, anno, metodo,
                                   minusvalenze_pregresse=minusvalenze,
                                   minus_by_year=minus_by_year)

            # XLSX output
            xlsx_path = params.get('output', '').strip()
            if not xlsx_path:
                xlsx_dir = os.path.dirname(csv_file)
                xlsx_path = os.path.join(xlsx_dir, f'tasse_{anno}.xlsx')

            output_xlsx(data, config, xlsx_path)

            # Text summary
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                output_text(data, config)
            summary = buf.getvalue()

            return {'xlsx_path': xlsx_path, 'summary': summary}

        except Exception as e:
            import traceback
            return {'error': f'{e}\n\n{traceback.format_exc()}'}


def main():
    api = Api(None)
    window = webview.create_window(
        'TasseIBKR',
        html=HTML,
        width=700,
        height=850,
        resizable=True,
        min_size=(600, 700),
        js_api=api,
    )
    api._window = window
    webview.start(debug=False)


if __name__ == '__main__':
    main()
