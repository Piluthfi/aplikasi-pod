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
    /* Styling Tombol */
    .stButton>button { border-radius: 8px; font-weight: 600; transition: all 0.3s ease; }
    .stButton>button:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,0.1); }
    
    /* Styling Input */
    .stTextInput>div>div>input, .stSelectbox>div>div>div, .stTextArea>div>textarea { border-radius: 8px !important; }
    
    /* Header Container */
    .main-header { background: linear-gradient(135deg, #0b5394, #3d85c6); padding: 20px; border-radius: 12px; color: white; margin-bottom: 25px; box-shadow: 0 4px 15px rgba(0,0,0,0.1); }
    .main-header h1 { color: white; margin: 0; font-size: 2.2rem; }
    .main-header p { color: #e0e0e0; margin: 5px 0 0 0; font-size: 1.1rem; }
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
    """Ekstrak Resi (15-16 digit) dan NPSN (8 digit) dari teks acak"""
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

# --- SIDEBAR: PENGATURAN KONEKSI ---
with st.sidebar:
    st.image("https://cdn-icons-png.flaticon.com/512/2912/2912764.png", width=60)
    st.markdown("### ⚙️ Koneksi Database")
    
    uploaded_json = st.file_uploader("1. Upload JSON Kredensial", type=['json'])
    if uploaded_json is not None:
        try:
            cert_dict = json.load(uploaded_json)
            scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
            creds = ServiceAccountCredentials.from_json_keyfile_dict(cert_dict, scope)
            st.session_state.gspread_client = gspread.authorize(creds)
            st.session_state.creds_uploaded = True
            st.success("✅ JSON Terbaca!")
        except Exception as e:
            st.error("JSON Tidak Valid.")

    direktorat = st.selectbox("2. Pilih Kategori", ["PAUD", "SD", "SMP", "SMA", "SMK", "SLB", "PNFI"])
    sheet_url = st.text_input("3. URL Google Sheets")

# --- UI HEADER UTAMA ---
st.markdown("""
<div class="main-header">
    <h1>🚀 Sistem Perekaman POD Kembali</h1>
    <p>Otomatisasi verifikasi resi, input massal, dan integrasi Google Sheets cerdas.</p>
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
            
            selected_ws = st.sidebar.selectbox("4. Pilih Tab Data", list_worksheets, 
                                     index=list_worksheets.index(direktorat) if direktorat in list_worksheets else 0)
            
            sheet = spreadsheet.worksheet(selected_ws)
            all_values = sheet.get_all_values()
            
            if len(all_values) > 1:
                headers = [str(h).strip() for h in all_values[0]]
                headers_upper = [h.upper() for h in headers]
                
                df_sheet = pd.DataFrame(all_values[1:], columns=headers)
                df_sheet['_GS_ROW_NUM'] = range(2, len(df_sheet) + 2)
                
                # Identifikasi Kolom Kunci
                if 'RESI' in headers_upper: col_resi = headers[headers_upper.index('RESI')]
                if 'NPSN' in headers_upper: col_npsn = headers[headers_upper.index('NPSN')]
                elif 'NOMOR NPSN' in headers_upper: col_npsn = headers[headers_upper.index('NOMOR NPSN')]
                
                df_sheet[col_resi] = df_sheet[col_resi].astype(str).str.strip()
                if col_npsn: df_sheet[col_npsn] = df_sheet[col_npsn].astype(str).str.strip()
                
                st.sidebar.success(f"✅ Terhubung ke Tab '{selected_ws}' ({len(df_sheet)} data)")
            else:
                st.sidebar.warning("Data kosong.")
        except Exception as e:
            st.error(f"Koneksi Ditolak. Pastikan email Service Account sudah jadi Editor. Error: {e}")
else:
    st.info("👈 Silakan selesaikan pengaturan di menu sebelah kiri (Sidebar) untuk mulai bekerja.")

# --- PROSES UTAMA ---
if df_sheet is not None and not df_sheet.empty and col_resi:
    
    # Tiga Mode Tab UI
    tab1, tab2, tab3 = st.tabs(["📄 Mode Upload PDF", "📋 Mode Input Massal (Copy-Paste)", "✏️ Mode Edit Tunggal"])

    # ================= TAB 1: UPLOAD PDF =================
    with tab1:
        st.markdown("### Ekstraksi dari File PDF")
        uploaded_pdf = st.file_uploader("Upload Dokumen POD (TMS)", type=['pdf'])
        if st.button("Proses PDF", type="primary", use_container_width=True) and uploaded_pdf:
            with st.spinner('Memindai PDF...'):
                pdf_bytes = uploaded_pdf.getvalue()
                no_por, resi_list = process_pdf(pdf_bytes)
                st.session_state.search_list = resi_list
                st.session_state.por_global = no_por
                st.session_state.bulk_data = None # Reset editor
            if not resi_list: st.warning("Tidak ada Resi yang terdeteksi di PDF.")

    # ================= TAB 2: INPUT MASSAL (COPY-PASTE) =================
    with tab2:
        st.markdown("### Input Resi / NPSN Massal")
        st.caption("Kamu bisa copy-paste puluhan resi atau npsn langsung dari Excel ke kotak di bawah ini.")
        text_massal = st.text_area("Paste Data Di Sini:", height=150, placeholder="Contoh:\n1009300902005830\n20251950\n1009200827170593...")
        
        col_btn1, col_btn2 = st.columns([1, 4])
        with col_btn1:
            if st.button("Cari Data", type="primary", use_container_width=True):
                extracted = extract_numbers(text_massal)
                st.session_state.search_list = extracted
                st.session_state.por_global = "" # Kosongkan karena tidak dari PDF
                st.session_state.bulk_data = None # Reset editor

    # ================= LOGIKA PENGOLAHAN MASSAL (Tampil Jika Ada Pencarian) =================
    if st.session_state.search_list:
        st.markdown("---")
        st.markdown("### ⚙️ Manajemen Data Massal")
        
        # Filter DataFrame berdasarkan Resi ATAU NPSN
        mask = df_sheet[col_resi].isin(st.session_state.search_list)
        if col_npsn:
            mask = mask | df_sheet[col_npsn].isin(st.session_state.search_list)
        
        matched_df = df_sheet[mask].copy()
        
        if not matched_df.empty:
            st.success(f"🎯 Berhasil menemukan **{len(matched_df)}** data yang cocok di sistem!")
            
            # Deteksi Kolom Target
            col_no_por = next((h for h in matched_df.columns if h.upper() in ['NOMOR PENYERAHAN', 'NO PENYERAHAN']), None)
            col_status = 'STATUS' if 'STATUS' in matched_df.columns else next((h for h in matched_df.columns if h.upper() == 'STATUS'), None)
            col_tgl = next((h for h in matched_df.columns if h.upper() in ['TANGGAL', 'TANGGAL POR']), None)
            
            # Inisialisasi Data Default ke Session State pertama kali
            if st.session_state.bulk_data is None:
                if col_no_por and st.session_state.por_global: matched_df[col_no_por] = st.session_state.por_global
                if col_status: matched_df[col_status] = "Done"
                if col_tgl: matched_df[col_tgl] = datetime.now().strftime("%d-%b-%Y")
                st.session_state.bulk_data = matched_df

            # PANEL KONTROL GLOBAL (BULK EDIT)
            with st.container():
                st.markdown("<div style='background-color: #f0f2f6; padding: 15px; border-radius: 10px; margin-bottom: 20px;'>", unsafe_allow_html=True)
                st.markdown("**🛠️ Terapkan Cepat ke Semua Baris (Global Edit)**")
                col_b1, col_b2, col_b3, col_b4 = st.columns(4)
                
                with col_b1: set_por = st.text_input("No. Penyerahan", value=st.session_state.por_global)
                with col_b2: set_status = st.selectbox("Status", ["Done", "Pending", "Return", ""])
                with col_b3: set_date = st.date_input("Tanggal", datetime.today())
                with col_b4:
                    st.markdown("<br>", unsafe_allow_html=True) # Spacer
                    if st.button("Terapkan ke Semua 👇", type="primary", use_container_width=True):
                        if col_no_por: st.session_state.bulk_data[col_no_por] = set_por
                        if col_status: st.session_state.bulk_data[col_status] = set_status
                        if col_tgl: st.session_state.bulk_data[col_tgl] = set_date.strftime("%d-%b-%Y")
                        st.rerun() # Refresh agar data editor terupdate
                st.markdown("</div>", unsafe_allow_html=True)

            # TABEL EDITOR (Interaktif)
            display_cols = [c for c in st.session_state.bulk_data.columns if c != '_GS_ROW_NUM']
            edited_df = st.data_editor(st.session_state.bulk_data[display_cols], use_container_width=True, height=400)
            
            # TOMBOL SIMPAN FINAL
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button("💾 Simpan Semua ke Google Sheets", type="primary", use_container_width=True):
                progress_bar = st.progress(0)
                status_text = st.empty()
                
                try:
                    total_rows = len(edited_df)
                    for i, (index, row) in enumerate(edited_df.iterrows()):
                        gs_row = st.session_state.bulk_data.loc[index, '_GS_ROW_NUM'] 
                        
                        for col_name in display_cols:
                            col_idx = headers.index(col_name) + 1
                            new_val = str(row[col_name]).strip()
                            if new_val.lower() != 'nan':
                                sheet.update_cell(int(gs_row), int(col_idx), new_val)
                        
                        progress_bar.progress((i + 1) / total_rows)
                        status_text.text(f"🚀 Memproses {i+1} dari {total_rows} data...")
                        
                    st.success(f"🎉 SUKSES! {total_rows} data telah diperbarui di Database.")
                    st.balloons()
                except Exception as e:
                    st.error(f"Gagal menyimpan: {e}")
        else:
            st.warning("⚠️ Tidak ada data yang cocok dengan pencarian di database ini.")


    # ================= TAB 3: MANUAL TUNGGAL =================
    with tab3:
        st.markdown("### Pencarian Satuan")
        search_single = st.text_input("🔍 Ketik Resi / NPSN:")
        
        if search_single:
            mask_single = df_sheet[col_resi].str.contains(search_single.strip(), case=False, na=False)
            if col_npsn: mask_single = mask_single | df_sheet[col_npsn].str.contains(search_single.strip(), case=False, na=False)
            
            result_df = df_sheet[mask_single]
            
            if not result_df.empty:
                st.info(f"**Ditemukan {len(result_df)} data:**")
                
                with st.form("form_manual_update"):
                    row_data = result_df.iloc[0].to_dict()
                    gs_row_target = row_data['_GS_ROW_NUM']
                    updated_data = {}
                    
                    col_a, col_b = st.columns(2)
                    for i, (key, val) in enumerate(row_data.items()):
                        if key == '_GS_ROW_NUM': continue
                        
                        with col_a if i % 2 == 0 else col_b:
                            if key.upper() == 'STATUS':
                                options = ["", "Done", "Pending", "Return"]
                                updated_data[key] = st.selectbox(key, options, index=options.index(val) if val in options else 0)
                            elif key.upper() in ['TANGGAL', 'TANGGAL POR']:
                                try:
                                    def_date = datetime.strptime(str(val), "%d-%b-%Y") if val else datetime.today()
                                except:
                                    def_date = datetime.today()
                                selected_date = st.date_input(key, def_date)
                                updated_data[key] = selected_date.strftime("%d-%b-%Y")
                            else:
                                clean_val = "" if pd.isna(val) else str(val)
                                updated_data[key] = st.text_input(key, value=clean_val)
                                
                    if st.form_submit_button("Simpan Perubahan Tunggal", type="primary"):
                        with st.spinner("Menyimpan..."):
                            for k, v in updated_data.items():
                                col_idx = headers.index(k) + 1
                                sheet.update_cell(int(gs_row_target), int(col_idx), str(v))
                            st.success("✅ Data berhasil diperbarui!")
            else:
                st.error("Data tidak ditemukan.")
