import streamlit as st
import pandas as pd
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import re
import pdfplumber
import io
import json
from datetime import datetime

# --- KONFIGURASI HALAMAN ---
st.set_page_config(page_title="Sistem POD Premium", page_icon="🚀", layout="wide", initial_sidebar_state="expanded")

# --- CUSTOM CSS UI/UX ---
st.markdown("""
<style>
    /* Styling Dasar */
    .stButton>button { border-radius: 8px; font-weight: 600; transition: all 0.3s ease; }
    .stButton>button:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,0.1); }
    .stTextInput>div>div>input, .stSelectbox>div>div>div, .stTextArea>div>textarea { border-radius: 8px !important; }
    
    /* Header Container */
    .main-header { background: linear-gradient(135deg, #1e3c72, #2a5298); padding: 25px; border-radius: 12px; color: white; margin-bottom: 25px; box-shadow: 0 8px 20px rgba(0,0,0,0.15); }
    .main-header h1 { color: white; margin: 0; font-size: 2.5rem; text-shadow: 2px 2px 4px rgba(0,0,0,0.2); }
    .main-header p { color: #e0e0e0; margin: 5px 0 0 0; font-size: 1.1rem; }
    
    /* Tombol Simpan Raksasa HIJAU (Pulse Effect) */
    .btn-save>button { background: linear-gradient(90deg, #11998e, #38ef7d) !important; color: white !important; font-size: 1.2rem !important; padding: 15px !important; box-shadow: 0 0 15px rgba(56, 239, 125, 0.5); animation: pulse-green 2s infinite; border: none; }
    @keyframes pulse-green { 0% { box-shadow: 0 0 0 0 rgba(56, 239, 125, 0.7); } 70% { box-shadow: 0 0 0 10px rgba(56, 239, 125, 0); } 100% { box-shadow: 0 0 0 0 rgba(56, 239, 125, 0); } }
</style>
""", unsafe_allow_html=True)

# --- INISIALISASI SESSION STATE ---
if 'gspread_client' not in st.session_state: st.session_state.gspread_client = None
if 'creds_uploaded' not in st.session_state: st.session_state.creds_uploaded = False
if 'bulk_data' not in st.session_state: st.session_state.bulk_data = None
if 'search_list' not in st.session_state: st.session_state.search_list = []
if 'por_global' not in st.session_state: st.session_state.por_global = ""

# --- FUNGSI BANTUAN ---
def extract_sheet_id(url):
    match = re.search(r'/d/([a-zA-Z0-9-_]+)', url)
    return match.group(1) if match else None

def extract_numbers(text):
    resi_list = re.findall(r'\b(\d{15,16})\b', text)
    npsn_list = re.findall(r'\b(\d{8})\b', text)
    return list(set(resi_list + npsn_list))

def process_pdf(pdf_bytes):
    no_penyerahan = ""
    list_angka = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                if not no_penyerahan:
                    match_por = re.search(r'(POR[A-Z0-9]+)', text)
                    if match_por: no_penyerahan = match_por.group(1)
                list_angka.extend(extract_numbers(text))
    return no_penyerahan, list(set(list_angka))

def identify_columns(headers):
    """Mencari kolom spesifik. Jika ada duplikat (misal Status & STATUS), ambil yang paling KANAN [-1]"""
    headers_upper = [str(h).upper().strip() for h in headers]
    
    # Pencarian cerdas (prioritas kanan)
    por_cols = [h for h in headers if str(h).upper().strip() in ['NOMOR PENYERAHAN', 'NO PENYERAHAN', 'NO. PENYERAHAN']]
    status_cols = [h for h in headers if str(h).upper().strip() == 'STATUS']
    tgl_cols = [h for h in headers if str(h).upper().strip() in ['TANGGAL', 'TANGGAL POR', 'TGL']]
    
    col_no_por = por_cols[-1] if por_cols else None
    col_status = status_cols[-1] if status_cols else None
    col_tgl = tgl_cols[-1] if tgl_cols else None
    
    return col_no_por, col_status, col_tgl

# --- SIDEBAR: PENGATURAN KONEKSI ---
with st.sidebar:
    st.markdown("### ⚙️ Engine Database")
    
    uploaded_json = st.file_uploader("1. Kredensial JSON", type=['json'])
    if uploaded_json is not None:
        try:
            cert_dict = json.load(uploaded_json)
            scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
            creds = ServiceAccountCredentials.from_json_keyfile_dict(cert_dict, scope)
            st.session_state.gspread_client = gspread.authorize(creds)
            st.session_state.creds_uploaded = True
            st.success("✅ Terautentikasi!")
        except Exception as e:
            st.error("JSON Tidak Valid.")

    direktorat = st.selectbox("2. Direktorat / Instansi", ["PAUD", "SD", "SMP", "SMA", "SMK", "SLB", "PNFI"])
    sheet_url = st.text_input("3. URL Spreadsheet Tujuan")

# --- UI HEADER UTAMA ---
st.markdown("""
<div class="main-header">
    <h1>🚀 Sistem Engine POD 2.0</h1>
    <p>Otomatisasi Verifikasi Resi, Batch Upload, dan Integrasi Google Sheets Tanpa Batas.</p>
</div>
""", unsafe_allow_html=True)

# --- LOGIKA KONEKSI GOOGLE SHEETS ---
sheet, df_sheet = None, None
col_resi, col_npsn = None, None
headers, headers_upper = [], []

if st.session_state.gspread_client and sheet_url:
    sheet_id = extract_sheet_id(sheet_url)
    if sheet_id:
        try:
            spreadsheet = st.session_state.gspread_client.open_by_key(sheet_id)
            list_worksheets = [ws.title for ws in spreadsheet.worksheets()]
            
            selected_ws = st.sidebar.selectbox("4. Tab Lembar Kerja", list_worksheets, 
                                     index=list_worksheets.index(direktorat) if direktorat in list_worksheets else 0)
            
            sheet = spreadsheet.worksheet(selected_ws)
            all_values = sheet.get_all_values()
            
            if len(all_values) > 1:
                headers = [str(h).strip() for h in all_values[0]]
                headers_upper = [h.upper() for h in headers]
                
                df_sheet = pd.DataFrame(all_values[1:], columns=headers)
                df_sheet['_GS_ROW_NUM'] = range(2, len(df_sheet) + 2)
                
                # Identifikasi Kolom Utama
                if 'RESI' in headers_upper: col_resi = headers[headers_upper.index('RESI')]
                if 'NPSN' in headers_upper: col_npsn = headers[headers_upper.index('NPSN')]
                elif 'NOMOR NPSN' in headers_upper: col_npsn = headers[headers_upper.index('NOMOR NPSN')]
                
                df_sheet[col_resi] = df_sheet[col_resi].astype(str).str.strip()
                if col_npsn: df_sheet[col_npsn] = df_sheet[col_npsn].astype(str).str.strip()
                
                st.sidebar.success(f"✅ Terhubung ({len(df_sheet)} Data)")
            else:
                st.sidebar.warning("Data kosong.")
        except Exception as e:
            st.error(f"Koneksi Ditolak. Pastikan email Service Account sudah menjadi Editor. Error: {e}")
else:
    st.info("👈 Selesaikan pengaturan di menu sebelah kiri untuk memulai mesin.")

# --- PROSES UTAMA ---
if df_sheet is not None and not df_sheet.empty and col_resi:
    
    # MODUL DIGABUNGKAN MENJADI 2 TABS
    tab1, tab2 = st.tabs(["📄 Modul Auto PDF", "🔍 Modul Cari & Edit (Satuan/Massal)"])

    # ================= TAB 1: UPLOAD PDF =================
    with tab1:
        st.markdown("### Ekstraksi Cerdas dari File PDF")
        uploaded_pdf = st.file_uploader("Upload Dokumen POD (TMS)", type=['pdf'])
        if st.button("Proses Analisis PDF", type="primary", use_container_width=True) and uploaded_pdf:
            with st.spinner('Memindai Dokumen...'):
                pdf_bytes = uploaded_pdf.getvalue()
                no_por, resi_list = process_pdf(pdf_bytes)
                st.session_state.search_list = resi_list
                st.session_state.por_global = no_por
                st.session_state.bulk_data = None 
            if not resi_list: st.warning("Tidak ada Resi yang terdeteksi di PDF.")

    # ================= TAB 2: INPUT SATUAN / MASSAL =================
    with tab2:
        st.markdown("### Mesin Pencari Data (Fleksibel)")
        st.caption("Kamu bisa mengetik **1 nomor resi/NPSN**, atau mem-paste **ratusan baris** sekaligus dari Excel. Mesin akan mendeteksinya secara otomatis.")
        text_massal = st.text_area("Ketik / Paste Data Di Sini:", height=150, placeholder="Contoh 1 data: 1009300902005830\nContoh banyak: Paste langsung dari excel...")
        
        col_btn1, col_btn2 = st.columns([1, 4])
        with col_btn1:
            if st.button("Temukan Data", type="primary", use_container_width=True):
                extracted = extract_numbers(text_massal)
                st.session_state.search_list = extracted
                st.session_state.por_global = "" 
                st.session_state.bulk_data = None 

    # ================= LOGIKA PENGOLAHAN (BERLAKU UNTUK KEDUA TAB) =================
    if st.session_state.search_list:
        st.markdown("---")
        
        mask = df_sheet[col_resi].isin(st.session_state.search_list)
        if col_npsn: mask = mask | df_sheet[col_npsn].isin(st.session_state.search_list)
        
        matched_df = df_sheet[mask].copy()
        
        if not matched_df.empty:
            st.success(f"🎯 Mesin mengunci **{len(matched_df)}** data dari spreadsheet.")
            
            # Identifikasi Kolom Cerdas
            col_no_por, col_status, col_tgl = identify_columns(headers)
            
            if st.session_state.bulk_data is None:
                if col_no_por and st.session_state.por_global: matched_df[col_no_por] = st.session_state.por_global
                if col_status: matched_df[col_status] = "DONE" # Kapital untuk Dropdown
                if col_tgl: matched_df[col_tgl] = datetime.now().strftime("%d-%b-%Y")
                st.session_state.bulk_data = matched_df

            # 1. PENGATURAN CEPAT
            st.markdown("<div style='background-color: #f8f9fa; padding: 20px; border-radius: 12px; border-left: 5px solid #0b5394; margin-bottom: 20px;'>", unsafe_allow_html=True)
            st.markdown("#### ⚡ 1. Pengaturan Cepat (Ubah Serentak)")
            col_b1, col_b2, col_b3, col_b4 = st.columns(4)
            
            with col_b1: set_por = st.text_input("No. Penyerahan", value=st.session_state.por_global)
            with col_b2: set_status = st.selectbox("Status", ["DONE", "PENDING", "RETURN", ""]) 
            with col_b3: set_date = st.date_input("Tanggal", datetime.today())
            with col_b4:
                st.markdown("<br>", unsafe_allow_html=True) 
                if st.button("Terapkan ke Semua 👇", use_container_width=True):
                    if col_no_por: st.session_state.bulk_data[col_no_por] = set_por
                    if col_status: st.session_state.bulk_data[col_status] = set_status
                    if col_tgl: st.session_state.bulk_data[col_tgl] = set_date.strftime("%d-%b-%Y")
                    st.rerun() 
            st.markdown("</div>", unsafe_allow_html=True)

            # 2. TOMBOL EKSPOR HIJAU (DIPOSISIKAN IDEAL DI ATAS TABEL)
            st.markdown("#### 💾 2. Eksekusi Penyimpanan")
            st.info("💡 Klik tombol **HIJAU** di bawah ini untuk menyimpan perubahan ke Google Sheets.")
            
            st.markdown("<div class='btn-save'>", unsafe_allow_html=True)
            if st.button("🚀 SIMPAN DATA KE GOOGLE SHEETS", use_container_width=True):
                with st.spinner("Mengirim paket data ke server Google secara serentak (Batch Update)..."):
                    try:
                        cells_to_update = []
                        total_rows = len(st.session_state.bulk_data)
                        display_cols = [c for c in st.session_state.bulk_data.columns if c != '_GS_ROW_NUM']
                        
                        # Menyiapkan Batch (Hanya 1 Request API)
                        for index, row in st.session_state.bulk_data.iterrows():
                            gs_row = int(row['_GS_ROW_NUM']) 
                            for col_name in display_cols:
                                col_idx = headers.index(col_name) + 1
                                new_val = str(row[col_name]).strip()
                                if new_val.lower() == 'nan': new_val = ""
                                cells_to_update.append(gspread.Cell(row=gs_row, col=col_idx, value=new_val))
                        
                        # Eksekusi Tembakan Sekaligus
                        sheet.update_cells(cells_to_update)
                        
                        st.success(f"🎉 LUAR BIASA! {total_rows} resi telah terekam di Google Sheets dalam satu detik.")
                        st.balloons()
                    except Exception as e:
                        st.error(f"Gagal menyimpan ke server: {e}")
            st.markdown("</div><br>", unsafe_allow_html=True)

            # 3. TABEL EDITOR 
            st.markdown("#### 📝 3. Review & Edit Tabel Data")
            st.caption("Ubah data manual langsung di dalam sel tabel. (👆 Scroll sedikit ke atas untuk menyimpan jika sudah selesai)")
            display_cols = [c for c in st.session_state.bulk_data.columns if c != '_GS_ROW_NUM']
            edited_df = st.data_editor(st.session_state.bulk_data[display_cols], use_container_width=True, height=450, hide_index=True)
            
            # KUNCI: Sinkronisasi memori (Cache Sync) agar manual edit tidak hilang
            st.session_state.bulk_data[display_cols] = edited_df[display_cols]

        else:
            st.warning("⚠️ Tidak ada data yang cocok dengan pencarian di database ini.")
