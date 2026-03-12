import streamlit as st
import pandas as pd
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import re
import pdfplumber
import tempfile
import os
from datetime import datetime

# --- KONFIGURASI HALAMAN ---
st.set_page_config(page_title="Sistem Otomatisasi POD", page_icon="📄", layout="wide")

# --- FUNGSI KONEKSI GOOGLE SHEETS ---
@st.cache_resource
def init_gspread(cert_file_path):
    """Menginisialisasi koneksi ke Google Sheets menggunakan file JSON kredensial."""
    scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
    creds = ServiceAccountCredentials.from_json_keyfile_name(cert_file_path, scope)
    client = gspread.authorize(creds)
    return client

def extract_sheet_id(url):
    """Mengekstrak ID Spreadsheet dari link URL."""
    match = re.search(r'/d/([a-zA-Z0-9-_]+)', url)
    if match:
        return match.group(1)
    return None

# --- FUNGSI EKSTRAKSI PDF ---
def process_pdf(pdf_file):
    """Membaca PDF dan mencari No Penyerahan serta daftar Resi."""
    no_penyerahan = None
    list_resi = []
    
    # Simpan file upload sementara agar bisa dibaca pdfplumber
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(pdf_file.getvalue())
        tmp_path = tmp.name

    try:
        with pdfplumber.open(tmp_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    # Cari No Penyerahan (Asumsi format POR diikuti huruf/angka)
                    # Berdasarkan contoh: PORKRW263969882
                    if not no_penyerahan:
                        match_por = re.search(r'(POR[A-Z0-9]+)', text)
                        if match_por:
                            no_penyerahan = match_por.group(1)
                    
                    # Cari Resi (Asumsi angka berurutan 15-16 digit, misal: 1009300902005830)
                    matches_resi = re.findall(r'\b(\d{15,16})\b', text)
                    list_resi.extend(matches_resi)
    finally:
        os.remove(tmp_path) # Bersihkan file sementara
        
    # Hapus duplikat resi jika ada
    list_resi = list(set(list_resi))
    return no_penyerahan, list_resi

# --- UI UTAMA APLIKASI ---
st.title("📄 Sistem Perekaman Dokumen POD Kembali")
st.markdown("Aplikasi web untuk mencocokkan data resi dari dokumen PDF ke Google Spreadsheets.")

# --- SIDEBAR: PENGATURAN & KONEKSI ---
with st.sidebar:
    st.header("⚙️ Pengaturan Sistem")
    
    # 1. Upload Kredensial (Service Account JSON)
    st.markdown("**1. File Kredensial (JSON)**")
    cert_file = st.file_uploader("Upload file Service Account JSON", type=['json'])
    
    # 2. Pilihan Direktorat
    st.markdown("**2. Pilih Direktorat**")
    direktorat = st.selectbox("Kategori Instansi", ["PAUD", "SD", "SMP", "SMA", "SMK", "SLB", "PNFI"])
    
    # 3. Input Target Link Spreadsheet
    st.markdown("**3. Target Database**")
    sheet_url = st.text_input("Paste Link Google Sheets di sini:")
    
    st.info("💡 Pastikan email Service Account sudah di-invite sebagai 'Editor' di link Google Sheets tersebut.")

# --- LOGIKA KONEKSI ---
client = None
sheet = None
df_sheet = None

if cert_file and sheet_url:
    try:
        # Simpan sementara file kredensial untuk gspread
        with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp_cert:
            tmp_cert.write(cert_file.getvalue())
            tmp_cert_path = tmp_cert.name
            
        client = init_gspread(tmp_cert_path)
        sheet_id = extract_sheet_id(sheet_url)
        
        if sheet_id:
            # Buka worksheet pertama (index 0)
            sheet = client.open_by_key(sheet_id).sheet1
            # Ambil semua data dan ubah ke Pandas DataFrame
            data = sheet.get_all_records()
            if data:
                df_sheet = pd.DataFrame(data)
                st.success(f"✅ Terhubung ke Database {direktorat}! Ditemukan {len(df_sheet)} baris data.")
            else:
                st.warning("Spreadsheet terhubung, tapi datanya masih kosong.")
        else:
            st.error("Link Google Sheets tidak valid. Pastikan formatnya benar.")
            
    except Exception as e:
        st.error(f"Gagal terhubung ke Google Sheets: {e}")

# --- TABS MENU UTAMA ---
if df_sheet is not None:
    tab1, tab2 = st.tabs(["📁 Mode Upload Batch (PDF)", "🔍 Mode Edit Manual (Per Resi)"])

    # ==========================================
    # TAB 1: UPLOAD BATCH VIA PDF
    # ==========================================
    with tab1:
        st.subheader("Otomatisasi Ekstraksi PDF")
        uploaded_pdf = st.file_uploader("Upload file dokumen PDF dari TMS", type=['pdf'])
        
        if uploaded_pdf:
            with st.spinner('Mengekstrak data dari PDF...'):
                no_por, resi_list = process_pdf(uploaded_pdf)
            
            st.write(f"**No. Penyerahan Ditemukan:** `{no_por if no_por else 'Tidak Terdeteksi'}`")
            st.write(f"**Jumlah Resi Ditemukan:** `{len(resi_list)} resi`")
            
            if resi_list:
                # Filter DataFrame Sheets yang resinya cocok dengan yang ada di PDF
                # Pastikan tipe data kolom RESI sama (string) agar bisa dicocokkan
                df_sheet.columns = df_sheet.columns.str.strip().str.upper() # Normalisasi nama kolom
                col_resi = 'RESI' if 'RESI' in df_sheet.columns else df_sheet.columns[1] # Fallback jika nama kolom beda
                
                df_sheet[col_resi] = df_sheet[col_resi].astype(str).str.strip()
                
                # Cari baris yang cocok
                matched_df = df_sheet[df_sheet[col_resi].isin(resi_list)].copy()
                
                if not matched_df.empty:
                    st.markdown("### 📝 Review & Edit Data Sebelum Disimpan")
                    st.info("Kamu bisa mengedit langsung tabel di bawah ini. Ubah status, tanggal, atau perbaiki teks.")
                    
                    # Otomatis isi kolom yang kosong
                    today_date = datetime.now().strftime("%Y-%m-%d")
                    
                    if 'NOMOR PENYERAHAN' in matched_df.columns and no_por:
                        matched_df['NOMOR PENYERAHAN'] = no_por
                    if 'STATUS' in matched_df.columns:
                        matched_df['STATUS'] = "Done" # Default dropdown value
                    if 'TANGGAL' in matched_df.columns:
                        matched_df['TANGGAL'] = today_date
                    if 'DIREKTORAT' in matched_df.columns:
                        matched_df['DIREKTORAT'] = direktorat

                    # Tampilkan Data Editor (Tabel Interaktif)
                    edited_df = st.data_editor(matched_df, use_container_width=True, num_rows="dynamic")
                    
                    if st.button("💾 Konfirmasi & Update ke Google Sheets", type="primary"):
                        with st.spinner("Memperbarui Google Sheets..."):
                            # Logic untuk update baris per baris ke Sheets
                            try:
                                # Mencari baris asli di spreadsheet
                                all_values = sheet.get_all_values()
                                headers = [h.strip().upper() for h in all_values[0]]
                                resi_index = headers.index(col_resi)
                                
                                updates_made = 0
                                for index, row in edited_df.iterrows():
                                    resi_target = str(row[col_resi])
                                    # Cari resi ini ada di baris ke berapa di Sheets (Ingat index + 1 karena header, dan +1 lagi karena list index 0)
                                    for row_num, sheet_row in enumerate(all_values[1:], start=2):
                                        if str(sheet_row[resi_index]).strip() == resi_target:
                                            # Update per cell sesuai kolom yang ada di editor
                                            for col_name in edited_df.columns:
                                                if col_name in headers:
                                                    col_idx = headers.index(col_name) + 1
                                                    new_val = str(row[col_name])
                                                    sheet.update_cell(row_num, col_idx, new_val)
                                            updates_made += 1
                                            break # Lanjut ke resi berikutnya
                                            
                                st.success(f"✅ Sukses memperbarui {updates_made} resi di database {direktorat}!")
                            except Exception as e:
                                st.error(f"Terjadi kesalahan saat menyimpan: {e}")
                else:
                    st.warning("Resi yang ada di PDF tidak ditemukan di Spreadsheet ini. Pastikan link Google Sheets sudah sesuai direktoratnya.")


    # ==========================================
    # TAB 2: EDIT MANUAL PER RESI
    # ==========================================
    with tab2:
        st.subheader("Pencarian & Edit Tunggal")
        search_resi = st.text_input("Masukkan Nomor Resi:")
        
        if search_resi:
            df_sheet.columns = df_sheet.columns.str.strip().str.upper()
            col_resi = 'RESI' if 'RESI' in df_sheet.columns else df_sheet.columns[1]
            df_sheet[col_resi] = df_sheet[col_resi].astype(str).str.strip()
            
            result_df = df_sheet[df_sheet[col_resi] == search_resi.strip()]
            
            if not result_df.empty:
                st.write("Data ditemukan. Silakan perbarui detail di bawah:")
                
                # Buat form dinamis berdasarkan kolom
                with st.form("manual_edit_form"):
                    row_data = result_df.iloc[0].to_dict()
                    updated_data = {}
                    
                    col1, col2 = st.columns(2)
                    for i, (key, val) in enumerate(row_data.items()):
                        # Bagi input menjadi 2 kolom agar rapi
                        with col1 if i % 2 == 0 else col2:
                            # Jika kolom status, jadikan dropdown
                            if key == 'STATUS':
                                options = ["", "Done", "Pending", "Return"]
                                default_idx = options.index(val) if val in options else 0
                                updated_data[key] = st.selectbox(key, options, index=default_idx)
                            elif key == 'DIREKTORAT':
                                options = ["PAUD", "SD", "SMP", "SMA", "SMK", "SLB", "PNFI"]
                                default_idx = options.index(val) if val in options else options.index(direktorat)
                                updated_data[key] = st.selectbox(key, options, index=default_idx)
                            elif key == 'TANGGAL':
                                current_date = datetime.now().strftime("%Y-%m-%d")
                                updated_data[key] = st.text_input(key, value=val if val else current_date)
                            else:
                                updated_data[key] = st.text_input(key, value=val)
                                
                    submitted = st.form_submit_button("Simpan Perubahan")
                    
                    if submitted:
                        with st.spinner("Menyimpan ke Google Sheets..."):
                            try:
                                all_values = sheet.get_all_values()
                                headers = [h.strip().upper() for h in all_values[0]]
                                resi_index = headers.index(col_resi)
                                
                                for row_num, sheet_row in enumerate(all_values[1:], start=2):
                                    if str(sheet_row[resi_index]).strip() == search_resi:
                                        for k, v in updated_data.items():
                                            if k in headers:
                                                col_idx = headers.index(k) + 1
                                                sheet.update_cell(row_num, col_idx, str(v))
                                        st.success("✅ Data berhasil diperbarui!")
                                        break
                            except Exception as e:
                                st.error(f"Gagal memperbarui: {e}")
            else:
                st.error("Nomor Resi tidak ditemukan di database ini.")
else:
    st.info("👈 Silakan unggah Kredensial JSON dan masukkan Target Link Google Sheets di menu sebelah kiri terlebih dahulu.")