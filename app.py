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
st.set_page_config(page_title="Sistem Otomatisasi POD", page_icon="📄", layout="wide")

# --- INISIALISASI SESSION STATE ---
# Ini mencegah JSON dan koneksi hilang saat halaman me-refresh
if 'gspread_client' not in st.session_state:
    st.session_state.gspread_client = None
if 'creds_uploaded' not in st.session_state:
    st.session_state.creds_uploaded = False

# --- FUNGSI BANTUAN ---
def extract_sheet_id(url):
    match = re.search(r'/d/([a-zA-Z0-9-_]+)', url)
    return match.group(1) if match else None

def process_pdf(pdf_bytes):
    no_penyerahan = None
    list_resi = []
    
    # Menggunakan io.BytesIO agar tidak perlu simpan file fisik (Cloud-friendly)
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                if not no_penyerahan:
                    match_por = re.search(r'(POR[A-Z0-9]+)', text)
                    if match_por:
                        no_penyerahan = match_por.group(1)
                matches_resi = re.findall(r'\b(\d{15,16})\b', text)
                list_resi.extend(matches_resi)
                
    return no_penyerahan, list(set(list_resi))

# --- HEADER UI ---
st.title("📄 Dashboard Otomatisasi POD Kembali")
st.markdown("---")

# --- BAGIAN 1: KONEKSI & PENGATURAN (Di atas agar jelas) ---
with st.expander("⚙️ Langkah 1: Pengaturan Sistem & Database (Klik untuk membuka/menutup)", expanded=not st.session_state.creds_uploaded):
    col_kiri, col_kanan = st.columns(2)
    
    with col_kiri:
        st.markdown("**1. Kredensial Sistem (JSON)**")
        uploaded_json = st.file_uploader("Upload file Service Account JSON", type=['json'])
        
        if uploaded_json is not None:
            try:
                # Membaca JSON langsung ke memory tanpa simpan file fisik
                cert_dict = json.load(uploaded_json)
                scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
                creds = ServiceAccountCredentials.from_json_keyfile_dict(cert_dict, scope)
                st.session_state.gspread_client = gspread.authorize(creds)
                st.session_state.creds_uploaded = True
                st.success("✅ Kredensial aktif dan tersimpan di memori!")
            except Exception as e:
                st.error(f"Gagal membaca JSON: {e}")

    with col_kanan:
        st.markdown("**2. Hubungkan ke Spreadsheet**")
        direktorat = st.selectbox("Pilih Kategori Direktorat:", ["PAUD", "SD", "SMP", "SMA", "SMK", "SLB", "PNFI"])
        sheet_url = st.text_input("Paste Link URL Google Sheets di sini:")

# --- BAGIAN 2: LOGIKA PEMILIHAN TAB/WORKSHEET (PENTING!) ---
sheet = None
df_sheet = None
col_resi = None
headers = []

if st.session_state.gspread_client and sheet_url:
    sheet_id = extract_sheet_id(sheet_url)
    if sheet_id:
        try:
            spreadsheet = st.session_state.gspread_client.open_by_key(sheet_id)
            # Mengambil SEMUA nama tab yang ada di file Sheets tersebut
            list_worksheets = [ws.title for ws in spreadsheet.worksheets()]
            
            st.markdown("### 📌 Langkah 2: Pilih Worksheet Target")
            # User HARUS memilih tab yang benar agar tidak salah sasaran (Misal salah nulis ke Tab SD padahal milih SMP)
            selected_ws = st.selectbox("Data berada di Tab/Worksheet mana?", list_worksheets, 
                                     index=list_worksheets.index(direktorat) if direktorat in list_worksheets else 0)
            
            # Membuka spesifik Tab yang dipilih
            sheet = spreadsheet.worksheet(selected_ws)
            all_values = sheet.get_all_values()
            
            if len(all_values) > 1:
                # Normalisasi Header
                headers = [str(h).strip().upper() for h in all_values[0]]
                
                # Membuat DataFrame dan menyisipkan Nomor Baris Asli Google Sheets (Sangat penting agar data tidak nyasar)
                df_sheet = pd.DataFrame(all_values[1:], columns=headers)
                df_sheet['_GS_ROW_NUM'] = range(2, len(df_sheet) + 2) # Baris di gspread mulai dari 1, data mulai di baris 2
                
                st.success(f"✅ Terhubung ke Tab **'{selected_ws}'**. Total data: {len(df_sheet)} baris.")
            else:
                st.warning("Worksheet ini masih kosong atau tidak memiliki header.")
        except Exception as e:
            st.error(f"Gagal memuat Spreadsheet. Pastikan email Service Account sudah dijadikan Editor. Error: {e}")

# --- BAGIAN 3: PROSES UTAMA ---
if df_sheet is not None and not df_sheet.empty:
    # Cari tahu mana kolom Resi
    if 'RESI' in headers:
        col_resi = 'RESI'
    elif len(headers) > 1:
        col_resi = headers[1] # Fallback asumsi resi di kolom ke-2
    else:
        st.error("Kolom RESI tidak ditemukan di Spreadsheet.")
        st.stop()
        
    df_sheet[col_resi] = df_sheet[col_resi].astype(str).str.strip()

    tab1, tab2 = st.tabs(["🚀 Mode Ekstraksi PDF (Batch)", "🔍 Mode Edit Manual (Per Resi)"])

    # ================= TAB 1: UPLOAD PDF =================
    with tab1:
        st.markdown("### Ekstraksi Otomatis dari PDF TMS")
        uploaded_pdf = st.file_uploader("Pilih file PDF Dokumen POD", type=['pdf'])
        
        if uploaded_pdf:
            with st.spinner('Membaca dokumen PDF...'):
                pdf_bytes = uploaded_pdf.getvalue()
                no_por, resi_list = process_pdf(pdf_bytes)
            
            st.info(f"**Hasil Deteksi PDF:** No Penyerahan `[{no_por or 'Tidak ditemukan'}]` | Ditemukan `{len(resi_list)}` resi.")
            
            if resi_list:
                # Cocokkan resi
                matched_df = df_sheet[df_sheet[col_resi].isin(resi_list)].copy()
                
                if not matched_df.empty:
                    st.markdown("#### 📝 Review & Koreksi Data")
                    st.caption("Tabel di bawah ini dapat diedit langsung. Silakan sesuaikan jika ada yang kurang.")
                    
                    # Otomatis isi data jika kolom tersedia
                    today_date = datetime.now().strftime("%Y-%m-%d")
                    if 'NOMOR PENYERAHAN' in matched_df.columns and no_por:
                        matched_df['NOMOR PENYERAHAN'] = no_por
                    if 'STATUS' in matched_df.columns:
                        matched_df['STATUS'] = "Done"
                    if 'TANGGAL' in matched_df.columns:
                        matched_df['TANGGAL'] = today_date
                    if 'DIREKTORAT' in matched_df.columns:
                        matched_df['DIREKTORAT'] = direktorat

                    # Hapus kolom _GS_ROW_NUM dari tampilan editor agar rapi
                    display_cols = [c for c in matched_df.columns if c != '_GS_ROW_NUM']
                    edited_df = st.data_editor(matched_df[display_cols], use_container_width=True)
                    
                    if st.button("💾 Simpan ke Google Sheets", type="primary", use_container_width=True):
                        progress_bar = st.progress(0)
                        status_text = st.empty()
                        
                        try:
                            total_rows = len(edited_df)
                            for i, (index, row) in enumerate(edited_df.iterrows()):
                                # Ambil nomor baris asli dari dataframe yang di-match sebelumnya
                                gs_row = matched_df.loc[index, '_GS_ROW_NUM'] 
                                
                                # Update per cell
                                for col_name in display_cols:
                                    col_idx = headers.index(col_name) + 1
                                    new_val = str(row[col_name]).strip()
                                    if new_val.lower() != 'nan': # Cegah masukin tulisan 'nan'
                                        sheet.update_cell(int(gs_row), int(col_idx), new_val)
                                
                                # Update Progress UI
                                progress_bar.progress((i + 1) / total_rows)
                                status_text.text(f"Menyimpan data {i+1} dari {total_rows}...")
                                
                            st.success(f"🎉 Berhasil menyimpan {total_rows} resi ke Worksheet '{selected_ws}'!")
                            st.toast('Pembaruan Berhasil!', icon='✅')
                        except Exception as e:
                            st.error(f"Gagal menyimpan ke sistem: {e}")
                else:
                    st.warning("⚠️ Tidak ada resi di PDF ini yang cocok dengan data di Spreadsheet.")


    # ================= TAB 2: MANUAL =================
    with tab2:
        st.markdown("### Pencarian Spesifik")
        search_resi = st.text_input("🔍 Ketik Nomor Resi / No POD:")
        
        if search_resi:
            result_df = df_sheet[df_sheet[col_resi].str.contains(search_resi.strip(), case=False, na=False)]
            
            if not result_df.empty:
                st.markdown(f"**Ditemukan {len(result_df)} data:**")
                
                with st.form("form_manual_update"):
                    row_data = result_df.iloc[0].to_dict()
                    gs_row_target = row_data['_GS_ROW_NUM']
                    updated_data = {}
                    
                    col_a, col_b = st.columns(2)
                    for i, (key, val) in enumerate(row_data.items()):
                        if key == '_GS_ROW_NUM': continue
                        
                        with col_a if i % 2 == 0 else col_b:
                            if key == 'STATUS':
                                options = ["", "Done", "Pending", "Return"]
                                default_idx = options.index(val) if val in options else 0
                                updated_data[key] = st.selectbox(key, options, index=default_idx)
                            elif key == 'DIREKTORAT':
                                updated_data[key] = st.text_input(key, value=direktorat)
                            else:
                                # Konversi 'nan' dari pandas menjadi kosong
                                clean_val = "" if pd.isna(val) else str(val)
                                updated_data[key] = st.text_input(key, value=clean_val)
                                
                    if st.form_submit_button("Simpan Perubahan Tunggal", type="primary"):
                        with st.spinner("Mengupdate data..."):
                            for k, v in updated_data.items():
                                col_idx = headers.index(k) + 1
                                sheet.update_cell(int(gs_row_target), int(col_idx), str(v))
                            st.success("✅ Data spesifik berhasil diperbarui!")
            else:
                st.error("Nomor Resi tidak ditemukan di Tab ini.")
