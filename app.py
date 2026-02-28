import os
import re
import json
import pickle
import traceback
import shutil
from datetime import datetime
import math
import streamlit as st
from streamlit_option_menu import option_menu
import fitz  # PyMuPDF
import glob
import google.generativeai as genai
from PIL import Image
import io

# --- Helper Functions ---
def create_html_download_content(raw_text):
    clean_html = re.sub(r"^```html\n|^```\n", "", raw_text, flags=re.MULTILINE)
    clean_html = re.sub(r"```$", "", clean_html, flags=re.MULTILINE).strip()
    html_template = f"""<!DOCTYPE html>\n<html lang="bn">\n<head>\n<meta charset="UTF-8">\n<meta name="viewport" content="width=device-width, initial-scale=1.0">\n<title>AI Generated Document</title>\n</head>\n<body>\n{clean_html}\n</body>\n</html>"""
    return html_template

def format_size(size_bytes):
    if size_bytes == 0: return "0 B"
    size_name = ("B", "KB", "MB", "GB", "TB")
    i = int(math.floor(math.log(size_bytes, 1024)))
    p = math.pow(1024, i)
    s = round(size_bytes / p, 2)
    return f"{s} {size_name[i]}"

# --- Config & Data Setup (Cloud Friendly) ---
APP_DATA_DIR = "DocAI_Data"
if not os.path.exists(APP_DATA_DIR): os.makedirs(APP_DATA_DIR)

CONFIG_FILE = os.path.join(APP_DATA_DIR, "config.json")
CHAT_FILE = os.path.join(APP_DATA_DIR, "chat_history.pkl")

def load_config():
    default_config = {
        "api_keys": [], "default_api_key": "",
        "general_output_dir": os.path.join(APP_DATA_DIR, "Outputs"),
        "prompt_import_dir": os.path.join(APP_DATA_DIR, "Prompts"),
        "pdf_to_img_dir": os.path.join(APP_DATA_DIR, "PDF_Images"),
        "split_pdf_dir": os.path.join(APP_DATA_DIR, "Split_PDFs")
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                saved_config = json.load(f)
                if "api_key" in saved_config and saved_config["api_key"]:
                    if saved_config["api_key"] not in saved_config.get("api_keys", []):
                        saved_config.setdefault("api_keys", []).append(saved_config["api_key"])
                    saved_config["default_api_key"] = saved_config.get("default_api_key", saved_config["api_key"])
                default_config.update(saved_config)
        except: pass
    return default_config

def save_config():
    with open(CONFIG_FILE, "w") as f:
        json.dump({
            "api_keys": st.session_state.api_keys, "default_api_key": st.session_state.default_api_key,
            "general_output_dir": st.session_state.general_output_dir, "prompt_import_dir": st.session_state.prompt_import_dir,
            "pdf_to_img_dir": st.session_state.pdf_to_img_dir, "split_pdf_dir": st.session_state.split_pdf_dir
        }, f)

def load_chats():
    if os.path.exists(CHAT_FILE):
        try:
            with open(CHAT_FILE, "rb") as f: return pickle.load(f)
        except: pass
    return {}

def save_chats():
    try:
        with open(CHAT_FILE, "wb") as f: pickle.dump(st.session_state.all_chats, f)
    except Exception as e: print(f"Failed to save chat: {e}")

# --- MAIN APP ---
try:
    st.set_page_config(page_title="Document & AI Assistant", layout="wide")
    app_config = load_config()

    if 'api_keys' not in st.session_state: st.session_state.api_keys = app_config["api_keys"]
    if 'default_api_key' not in st.session_state: st.session_state.default_api_key = app_config["default_api_key"]
    for key in ["general_output_dir", "prompt_import_dir", "pdf_to_img_dir", "split_pdf_dir"]:
        if key not in st.session_state: st.session_state[key] = app_config[key]
        if not os.path.exists(st.session_state[key]): os.makedirs(st.session_state[key])

    if 'clipboard' not in st.session_state: st.session_state.clipboard = {"path": None, "action": None}
    if 'rename_target' not in st.session_state: st.session_state.rename_target = None
    if 'extract_uploader_key' not in st.session_state: st.session_state.extract_uploader_key = 0
    if 'latest_extract_output' not in st.session_state: st.session_state.latest_extract_output = ""
    if 'all_chats' not in st.session_state: st.session_state.all_chats = load_chats()

    current_key = st.session_state.default_api_key
    if current_key and current_key not in st.session_state.all_chats:
        st.session_state.all_chats[current_key] = {"Chat 1": {"display": [], "api": []}}

    if 'chat_sessions' not in st.session_state or st.session_state.get('last_used_key') != current_key:
        if current_key:
            st.session_state.chat_sessions = st.session_state.all_chats[current_key]
            st.session_state.current_chat = list(st.session_state.chat_sessions.keys())[-1]
        else:
            st.session_state.chat_sessions = {"Chat 1": {"display": [], "api": []}}
            st.session_state.current_chat = "Chat 1"
        st.session_state.last_used_key = current_key

    if 'chat_counter' not in st.session_state: st.session_state.chat_counter = len(st.session_state.chat_sessions)
    if 'chat_uploader_key' not in st.session_state: st.session_state.chat_uploader_key = 1000

    def configure_gemini():
        if st.session_state.default_api_key:
            genai.configure(api_key=st.session_state.default_api_key)
            return genai.GenerativeModel(model_name="gemini-2.5-flash", system_instruction="You are a helpful assistant. Always use MathML instead of LaTeX. Ensure no spelling mistakes in Bengali and English.")
        return None

    def load_preset_prompts():
        prompts_dict = {"Select a preset prompt...": ""}
        if os.path.exists(st.session_state.prompt_import_dir):
            for file_path in glob.glob(os.path.join(st.session_state.prompt_import_dir, "*.txt")):
                try:
                    with open(file_path, 'r', encoding='utf-8') as f: prompts_dict[os.path.splitext(os.path.basename(file_path))[0]] = f.read()
                except: pass
        return prompts_dict

    with st.sidebar:
        st.title("মেনু")
        selected = option_menu(None, ["Tools", "Extract From File", "Chat", "File Manager", "Settings"], icons=["tools", "file-earmark-text", "chat-dots", "folder", "gear"], menu_icon="cast", default_index=1)
        tool_action = st.radio("Select Tool:", ["PDF to Image Converter", "Split PDF"]) if selected == "Tools" else None

    # --- TOOLS ---
    if selected == "Tools":
        st.header(f"🛠️ {tool_action}")
        if tool_action == "PDF to Image Converter":
            pdf_file = st.file_uploader("Upload PDF", type=['pdf'], key="pdf_to_img")
            output_dir = st.session_state.pdf_to_img_dir
            st.info(f"Saved internally to: **File Manager -> {output_dir}**")
            
            if st.button("Convert to Images") and pdf_file:
                doc = fitz.open(stream=pdf_file.read(), filetype="pdf")
                progress_bar = st.progress(0)
                for i in range(len(doc)):
                    doc.load_page(i).get_pixmap(dpi=300).save(os.path.join(output_dir, f"File{str(i+1).zfill(3)}.jpg"))
                    progress_bar.progress((i + 1) / len(doc))
                st.success("✅ Converted and saved!")
                doc.close()

        elif tool_action == "Split PDF":
            pdf_file = st.file_uploader("Upload PDF to Split", type=['pdf'], key="pdf_to_split")
            split_pages = st.number_input("Split every X pages:", min_value=1, value=5, step=1)
            output_dir = st.session_state.split_pdf_dir
            
            if st.button("Split PDF") and pdf_file:
                doc = fitz.open(stream=pdf_file.read(), filetype="pdf")
                total_pages = len(doc)
                progress_bar = st.progress(0)
                for start_idx in range(0, total_pages, split_pages):
                    end_idx = min(start_idx + split_pages - 1, total_pages - 1)
                    new_doc = fitz.open()
                    new_doc.insert_pdf(doc, from_page=start_idx, to_page=end_idx)
                    new_doc.save(os.path.join(output_dir, f"{os.path.splitext(pdf_file.name)[0]}_pages_{start_idx+1}_to_{end_idx+1}.pdf"))
                    new_doc.close()
                    progress_bar.progress((end_idx + 1) / total_pages)
                doc.close()
                st.success("✅ PDF split successfully!")

    # --- EXTRACT FROM FILE ---
    elif selected == "Extract From File":
        st.header("📄 Extract & Process Data")
        uploaded_files = st.file_uploader("Upload multiple files", type=['pdf', 'html', 'txt', 'png', 'jpg', 'jpeg'], accept_multiple_files=True, key=f"ext_upload_{st.session_state.extract_uploader_key}")
        
        preset_dict_ext = load_preset_prompts()
        prompt = st.text_area("Enter your prompt:", value=preset_dict_ext[st.selectbox("Load Preset Prompt:", list(preset_dict_ext.keys()), key="ext_preset")], height=150)
        output_type = st.radio("Output Format:", ("Simple Text", "HTML in Code Block", "Default as Gemini", "Custom Format"), horizontal=True)
        custom_format_text = st.text_area("Custom format requirements:") if output_type == "Custom Format" else ""

        col_proc, col_clear, col_down = st.columns([2, 2, 4])
        with col_proc: process_btn = st.button("Process & Extract")
        with col_clear:
            if st.button("🗑️ Clear Files"):
                st.session_state.extract_uploader_key += 1; st.session_state.latest_extract_output = ""; st.rerun()
            
        if process_btn:
            if not st.session_state.default_api_key: st.error("Please set API Key in Settings.")
            elif uploaded_files and prompt:
                model = configure_gemini()
                if model:
                    with st.spinner("Processing..."):
                        try:
                            uploaded_files = sorted(uploaded_files, key=lambda x: x.name)
                            gemini_contents = [prompt + (f"\n\n[Follow custom format: {custom_format_text}]" if output_type == "Custom Format" else "")]
                            
                            for f in uploaded_files:
                                ext = f.name.split('.')[-1].lower()
                                if ext in ['png', 'jpg', 'jpeg']: gemini_contents.append(Image.open(f))
                                elif ext in ['txt', 'html']: gemini_contents.append(f"\n--- {f.name} ---\n{f.read().decode('utf-8')}\n")
                                elif ext == 'pdf':
                                    doc = fitz.open(stream=f.read(), filetype="pdf")
                                    for i in range(len(doc)): gemini_contents.append(Image.open(io.BytesIO(doc.load_page(i).get_pixmap(dpi=200).tobytes("png"))))
                                    doc.close()
                            st.session_state.latest_extract_output = model.generate_content(gemini_contents).text
                            st.success("Complete!")
                        except Exception as e: st.error(f"Error: {e}")
            else: st.warning("Upload files and enter prompt.")

        if st.session_state.latest_extract_output:
            resp = st.session_state.latest_extract_output
            if output_type == "HTML in Code Block":
                with col_down: st.download_button("📥 Download HTML", create_html_download_content(resp), "Extracted.html", "text/html")
            tab1, tab2 = st.tabs(["Output", "Raw view"])
            with tab1: st.code(resp, language='html') if output_type == "HTML in Code Block" else st.markdown(resp)
            with tab2: st.text(resp)

    # --- CHAT ---
    elif selected == "Chat":
        col_new, col_sel, col_preset = st.columns([1, 2, 2])
        with col_new:
            if st.button("➕ New Chat"):
                st.session_state.chat_counter += 1
                new_chat = f"Chat {st.session_state.chat_counter}"
                st.session_state.chat_sessions[new_chat] = {"display": [], "api": []}
                st.session_state.current_chat = new_chat
                st.session_state.all_chats[st.session_state.default_api_key] = st.session_state.chat_sessions
                save_chats(); st.rerun()
        with col_sel:
            selected_chat = st.selectbox("Select Session:", list(st.session_state.chat_sessions.keys()), index=list(st.session_state.chat_sessions.keys()).index(st.session_state.current_chat) if st.session_state.current_chat in st.session_state.chat_sessions else 0)
            if selected_chat != st.session_state.current_chat: st.session_state.current_chat = selected_chat; st.rerun()
        with col_preset:
            preset_dict_chat = load_preset_prompts()
            selected_preset_chat = st.selectbox("Load Preset Prompt:", list(preset_dict_chat.keys()), key="chat_preset_sel")
        
        st.markdown("---")
        for message in st.session_state.chat_sessions[st.session_state.current_chat]["display"]:
            with st.chat_message(message["role"]): st.markdown(message["content"])

        with st.expander("📎 Attach Files & Settings", expanded=False):
            chat_files = st.file_uploader("Attach file(s):", type=['pdf', 'html', 'txt', 'png', 'jpg'], accept_multiple_files=True, key=f"chat_upload_{st.session_state.chat_uploader_key}")
            output_type_chat = st.radio("Select Output Format for Chat:", ("Simple Text", "HTML in Code Block", "Default", "Custom"), horizontal=True)

        chat_prompt = st.text_area("✏️ Edit Preset Prompt:", value=preset_dict_chat[selected_preset_chat], height=150) if selected_preset_chat != "Select a preset prompt..." else st.chat_input("Message Gemini...")
        
        if (selected_preset_chat != "Select a preset prompt..." and st.button("🚀 Send Preset")) or (selected_preset_chat == "Select a preset prompt..." and chat_prompt):
            user_parts = [chat_prompt]
            display_adds = f"\n\n*(Attached {len(chat_files)} files)*" if chat_files else ""
            
            if chat_files:
                for f in chat_files:
                    ext = f.name.split('.')[-1].lower()
                    if ext in ['png', 'jpg', 'jpeg']: user_parts.append(Image.open(f).copy())
                    elif ext in ['txt', 'html']: user_parts.append(f"\n--- {f.name} ---\n{f.read().decode('utf-8')}\n")
                    elif ext == 'pdf':
                        doc = fitz.open(stream=f.read(), filetype="pdf")
                        for i in range(min(5, len(doc))): user_parts.append(Image.open(io.BytesIO(doc.load_page(i).get_pixmap(dpi=150).tobytes("png"))).copy())
                        doc.close()
            
            st.session_state.chat_sessions[st.session_state.current_chat]["api"].append({"role": "user", "parts": user_parts})
            st.session_state.chat_sessions[st.session_state.current_chat]["display"].append({"role": "user", "content": chat_prompt + display_adds})
            with st.chat_message("user"): st.markdown(chat_prompt + display_adds)
            st.session_state.chat_uploader_key += 1

            model = configure_gemini()
            if model:
                with st.chat_message("model"):
                    with st.spinner("Typing..."):
                        try:
                            response = model.generate_content(st.session_state.chat_sessions[st.session_state.current_chat]["api"])
                            st.markdown(response.text)
                            st.session_state.chat_sessions[st.session_state.current_chat]["api"].append({"role": "model", "parts": [response.text]})
                            st.session_state.chat_sessions[st.session_state.current_chat]["display"].append({"role": "model", "content": response.text})
                            st.session_state.all_chats[st.session_state.default_api_key] = st.session_state.chat_sessions
                            save_chats()
                        except Exception as e:
                            st.error(f"Error: {e}"); st.session_state.chat_sessions[st.session_state.current_chat]["api"].pop(); st.session_state.chat_sessions[st.session_state.current_chat]["display"].pop()
            if selected_preset_chat != "Select a preset prompt...": st.session_state.chat_preset_sel = "Select a preset prompt..."; st.rerun()

    # --- FILE MANAGER ---
    elif selected == "File Manager":
        st.header("🗂️ File Manager")
        paths_map = {"Images Output": st.session_state.pdf_to_img_dir, "Split PDFs": st.session_state.split_pdf_dir, "Prompts Import": st.session_state.prompt_import_dir, "General Outputs": st.session_state.general_output_dir}
        unique_paths = {}; [unique_paths.setdefault(p, []).append(n) for n, p in paths_map.items()]
        path_list = list(unique_paths.keys())
        
        def render_file_manager_panel(dir_path, labels, panel_idx):
            themes = [{"top": "rgba(41, 128, 185, 0.15)", "bottom": "rgba(41, 128, 185, 0.05)", "border": "rgba(41, 128, 185, 0.5)"}, {"top": "rgba(39, 174, 96, 0.15)", "bottom": "rgba(39, 174, 96, 0.05)", "border": "rgba(39, 174, 96, 0.5)"}, {"top": "rgba(142, 68, 173, 0.15)", "bottom": "rgba(142, 68, 173, 0.05)", "border": "rgba(142, 68, 173, 0.5)"}, {"top": "rgba(230, 126, 34, 0.15)", "bottom": "rgba(230, 126, 34, 0.05)", "border": "rgba(230, 126, 34, 0.5)"}]
            t = themes[panel_idx % 4]
            with st.container(border=True):
                st.markdown(f"""<div style="background-color: {t['top']}; padding: 10px; border-radius: 8px 8px 0 0; border-bottom: 2px solid {t['border']}; margin-bottom: 10px;">
                    <h4 style="margin: 0px; font-size: 15px;">📁 {' & '.join(labels)}</h4><span style="font-size: 11px;">Path: {dir_path}</span></div>""", unsafe_allow_html=True)
                
                try: files = os.listdir(dir_path)
                except: files = []; st.error("Directory not found!")

                file_data = []
                for f in files:
                    full_path = os.path.join(dir_path, f)
                    if os.path.isfile(full_path):
                        stat = os.stat(full_path)
                        file_data.append({"Name": f, "Size": format_size(stat.st_size), "Date": datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d'), "Path": full_path})

                if not file_data: st.info("Folder is empty."); return
                
                st.dataframe([{"Name": f["Name"], "Date": f["Date"], "Size": f["Size"]} for f in file_data], use_container_width=True)
                
                st.markdown(f"<hr style='margin-top: 10px; margin-bottom: 5px; border-top: 1px dashed {t['border']};'>", unsafe_allow_html=True)
                sel_f = st.selectbox("Select File to Delete:", ["-- Select --"] + [f["Name"] for f in file_data], key=f"sel_{panel_idx}")
                if sel_f != "-- Select --":
                    if st.button("🗑️ Delete File", key=f"del_{panel_idx}"):
                        os.remove(next(item for item in file_data if item["Name"] == sel_f)["Path"]); st.rerun()

        if len(path_list) == 1: render_file_manager_panel(path_list[0], unique_paths[path_list[0]], 0)
        else:
            for i in range(0, len(path_list), 2):
                cols = st.columns(2)
                for j in range(2):
                    if i + j < len(path_list):
                        with cols[j]: render_file_manager_panel(path_list[i+j], unique_paths[path_list[i+j]], i+j)

    # --- SETTINGS ---
    elif selected == "Settings":
        st.header("⚙️ Settings")
        
        st.subheader("1. API Configuration")
        col_key1, col_key2 = st.columns([3, 1])
        with col_key1:
            if st.session_state.api_keys:
                selected_key = st.selectbox("Select Active API Key:", st.session_state.api_keys, index=st.session_state.api_keys.index(st.session_state.default_api_key) if st.session_state.default_api_key in st.session_state.api_keys else 0)
                if selected_key != st.session_state.default_api_key: st.session_state.default_api_key = selected_key; save_config(); st.rerun()
            else: st.warning("No API keys added.")
        with col_key2:
            st.write(""); st.write("")
            if st.session_state.api_keys and st.button("🗑️ Remove Key"):
                st.session_state.api_keys.remove(st.session_state.default_api_key); st.session_state.default_api_key = st.session_state.api_keys[0] if st.session_state.api_keys else ""; save_config(); st.rerun()

        new_key = st.text_input("Add New API Key:", type="password")
        if st.button("➕ Add Key") and new_key and new_key not in st.session_state.api_keys:
            st.session_state.api_keys.append(new_key); st.session_state.default_api_key = new_key; save_config(); st.success("Added!"); st.rerun()
        
        st.markdown("---")
        st.subheader("2. Backup & Restore Settings (JSON)")
        col_ex, col_im = st.columns(2)
        with col_ex:
            st.write("**Export Settings:**")
            if os.path.exists(CONFIG_FILE): st.download_button("📤 Download config.json", data=open(CONFIG_FILE, "r").read(), file_name="config.json", mime="application/json")
        with col_im:
            st.write("**Import Settings:**")
            uploaded_config = st.file_uploader("Upload config.json", type=['json'], key="config_uploader")
            if uploaded_config and st.button("📥 Import & Apply"):
                try:
                    with open(CONFIG_FILE, "w") as f: json.dump(json.load(uploaded_config), f)
                    st.success("Imported successfully! Please restart the app."); st.rerun()
                except Exception as e: st.error(f"Invalid JSON: {e}")

except Exception as e:
    st.error("Error occurred!")
    st.code(traceback.format_exc(), language='python')
