import sys
import os
import subprocess
import ctypes
import re
import json
import pickle
import traceback
import shutil
from datetime import datetime
import math
import platform

# --- 0. PLATFORM DETECTION & ADMIN PRIVILEGES ---
is_windows = os.name == 'nt'

if is_windows:
    def is_admin():
        try:
            return ctypes.windll.shell32.IsUserAnAdmin()
        except:
            return False

    if not is_admin():
        print("Requesting Administrator privileges...")
        script_path = os.path.abspath(__file__)
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{script_path}"', None, 1)
        sys.exit()

# --- 1. DOUBLE-CLICK RUN SUPPORT (WINDOWS ONLY) ---
if is_windows and "STREAMLIT_RUNNING" not in os.environ:
    os.environ["STREAMLIT_RUNNING"] = "1"
    print("Launching Document & AI Assistant... Please wait.")
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    try:
        subprocess.run([sys.executable, "-m", "streamlit", "run", os.path.abspath(__file__)])
    except Exception as e:
        print(f"Error launching Streamlit: {e}")
        input("Press Enter to exit...")
    sys.exit()

# --- 2. IMPORT LIBRARIES ---
try:
    import streamlit as st
    from streamlit_option_menu import option_menu
    import fitz  # PyMuPDF
    import glob
    import google.generativeai as genai
    from PIL import Image
    import io
except ImportError as e:
    print("===============================================================")
    print(f"❌ LIBRARY MISSING ERROR: {e}")
    print("===============================================================")
    print("Please install required libraries by running:")
    print("pip install streamlit PyMuPDF google-generativeai pillow streamlit-option-menu")
    sys.exit()

# --- Helper Functions ---
def open_folder(path):
    if is_windows and os.path.exists(path):
        os.startfile(path)
    else:
        st.info("💡 You are on Mobile/Cloud. Please go to the 'File Manager' tab to view and download your files.")

def create_html_download_content(raw_text):
    clean_html = re.sub(r"^```html\n|^```\n", "", raw_text, flags=re.MULTILINE)
    clean_html = re.sub(r"```$", "", clean_html, flags=re.MULTILINE).strip()
    html_template = f"""<!DOCTYPE html>
<html lang="bn">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI Generated Document</title>
</head>
<body>
    {clean_html}
</body>
</html>"""
    return html_template

def format_size(size_bytes):
    if size_bytes == 0: return "0 B"
    size_name = ("B", "KB", "MB", "GB", "TB")
    i = int(math.floor(math.log(size_bytes, 1024)))
    p = math.pow(1024, i)
    s = round(size_bytes / p, 2)
    return f"{s} {size_name[i]}"

# --- Config & Data Persistence Setup (UNIVERSAL PATHS) ---
# অ্যাপ যেখানে আছে, সেখানেই 'DocAI_Data' নামে ফোল্ডার তৈরি হবে, যা মোবাইল ও পিসি সব জায়গায় কাজ করবে।
APP_DATA_DIR = os.path.join(os.getcwd(), 'DocAI_Data')

if not os.path.exists(APP_DATA_DIR):
    os.makedirs(APP_DATA_DIR)

CONFIG_FILE = os.path.join(APP_DATA_DIR, "config.json")
CHAT_FILE = os.path.join(APP_DATA_DIR, "chat_history.pkl")

def load_config():
    default_config = {
        "api_keys": [],
        "default_api_key": "",
        "general_output_dir": os.path.join(APP_DATA_DIR, "General_Output"),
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
        except Exception: pass
    return default_config

def save_config():
    config_data = {
        "api_keys": st.session_state.api_keys,
        "default_api_key": st.session_state.default_api_key,
        "general_output_dir": st.session_state.general_output_dir,
        "prompt_import_dir": st.session_state.prompt_import_dir,
        "pdf_to_img_dir": st.session_state.pdf_to_img_dir,
        "split_pdf_dir": st.session_state.split_pdf_dir
    }
    with open(CONFIG_FILE, "w") as f:
        json.dump(config_data, f)

def load_chats():
    if os.path.exists(CHAT_FILE):
        try:
            with open(CHAT_FILE, "rb") as f:
                return pickle.load(f)
        except Exception: pass
    return {}

def save_chats():
    try:
        with open(CHAT_FILE, "wb") as f:
            pickle.dump(st.session_state.all_chats, f)
    except Exception as e:
        print(f"Failed to save chat history: {e}")

# --- 3. MAIN APPLICATION LOGIC ---
try:
    st.set_page_config(page_title="Document & AI Assistant", layout="wide")
    app_config = load_config()

    # Session States
    if 'api_keys' not in st.session_state: st.session_state.api_keys = app_config["api_keys"]
    if 'default_api_key' not in st.session_state: st.session_state.default_api_key = app_config["default_api_key"]
    if 'general_output_dir' not in st.session_state: st.session_state.general_output_dir = app_config["general_output_dir"]
    if 'prompt_import_dir' not in st.session_state: st.session_state.prompt_import_dir = app_config["prompt_import_dir"]
    if 'pdf_to_img_dir' not in st.session_state: st.session_state.pdf_to_img_dir = app_config["pdf_to_img_dir"]
    if 'split_pdf_dir' not in st.session_state: st.session_state.split_pdf_dir = app_config["split_pdf_dir"]
    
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
            model = genai.GenerativeModel(model_name="gemini-2.5-flash", system_instruction="You are a helpful assistant. Always use MathML instead of LaTeX for math equations. Ensure no spelling mistakes in Bengali and English.")
            return model
        return None

    def load_preset_prompts():
        prompts_dict = {"Select a preset prompt...": ""}
        if os.path.exists(st.session_state.prompt_import_dir):
            for file_path in glob.glob(os.path.join(st.session_state.prompt_import_dir, "*.txt")):
                file_name = os.path.splitext(os.path.basename(file_path))[0]
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        prompts_dict[file_name] = f.read()
                except Exception:
                    pass
        return prompts_dict

    with st.sidebar:
        st.title("মেনু")
        selected = option_menu(
            menu_title=None,
            options=["Tools", "Extract From File", "Chat", "File Manager", "Settings"],
            icons=["tools", "file-earmark-text", "chat-dots", "folder", "gear"],
            menu_icon="cast",
            default_index=1,
        )
        tool_action = st.radio("Select Tool:", ["PDF to Image Converter", "Split PDF"]) if selected == "Tools" else None

    # Ensure all directories exist
    for d in [st.session_state.general_output_dir, st.session_state.prompt_import_dir, st.session_state.pdf_to_img_dir, st.session_state.split_pdf_dir]:
        if not os.path.exists(d): os.makedirs(d)

    # --- TOOLS ---
    if selected == "Tools":
        st.header(f"🛠️ {tool_action}")
        
        if tool_action == "PDF to Image Converter":
            pdf_file = st.file_uploader("Upload PDF", type=['pdf'], key="pdf_to_img")
            output_dir = st.session_state.pdf_to_img_dir
            st.info(f"Files will be saved internally to: **File Manager -> Images Output**")
            
            if st.button("Convert to Images") and pdf_file:
                pdf_bytes = pdf_file.read()
                doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                st.success(f"Processing {len(doc)} pages...")
                progress_bar = st.progress(0)
                
                for i in range(len(doc)):
                    page = doc.load_page(i)
                    pix = page.get_pixmap(dpi=300)
                    image_path = os.path.join(output_dir, f"File{str(i+1).zfill(3)}.jpg")
                    pix.save(image_path)
                    progress_bar.progress((i + 1) / len(doc))
                    
                st.success(f"✅ All pages converted and saved!")
                doc.close()
            
            st.markdown("---")
            if st.button("📂 Open Output Folder"): open_folder(output_dir)

        elif tool_action == "Split PDF":
            pdf_file = st.file_uploader("Upload PDF to Split", type=['pdf'], key="pdf_to_split")
            split_pages = st.number_input("Split every X pages:", min_value=1, value=5, step=1)
            output_dir = st.session_state.split_pdf_dir
            st.info(f"Files will be saved internally to: **File Manager -> Split PDFs**")
                
            if st.button("Split PDF") and pdf_file:
                pdf_bytes = pdf_file.read()
                doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                total_pages = len(doc)
                st.success(f"Splitting {total_pages} pages...")
                progress_bar = st.progress(0)
                split_count = 0
                
                for start_idx in range(0, total_pages, split_pages):
                    end_idx = min(start_idx + split_pages - 1, total_pages - 1)
                    new_doc = fitz.open()
                    new_doc.insert_pdf(doc, from_page=start_idx, to_page=end_idx)
                    base_name = os.path.splitext(pdf_file.name)[0]
                    save_path = os.path.join(output_dir, f"{base_name}_pages_{start_idx+1}_to_{end_idx+1}.pdf")
                    new_doc.save(save_path)
                    new_doc.close()
                    split_count += 1
                    progress_bar.progress((end_idx + 1) / total_pages)
                
                doc.close()
                st.success(f"✅ PDF successfully split into {split_count} files!")

            st.markdown("---")
            if st.button("📂 Open Output Folder"): open_folder(output_dir)

    # --- EXTRACT FROM FILE ---
    elif selected == "Extract From File":
        st.header("📄 Extract & Process Data From Files")
        
        uploaded_files = st.file_uploader("Upload multiple files (Image, PDF, HTML, TXT)", 
                                          type=['pdf', 'html', 'txt', 'png', 'jpg', 'jpeg'], 
                                          accept_multiple_files=True,
                                          key=f"ext_upload_{st.session_state.extract_uploader_key}")
        
        preset_dict_ext = load_preset_prompts()
        selected_preset_ext = st.selectbox("Load Preset Prompt:", list(preset_dict_ext.keys()), key="ext_preset_sel")
        
        default_ext_prompt = preset_dict_ext[selected_preset_ext]
        prompt = st.text_area("Enter your prompt (Unlimited characters supported):", value=default_ext_prompt, height=150)
        
        output_type = st.radio("Select Output Format:", ("Simple Text", "HTML in Code Block", "Default as Gemini", "Custom Format"), horizontal=True)
        custom_format_text = st.text_area("Describe your custom format requirements:") if output_type == "Custom Format" else ""

        col_proc, col_clear, col_down = st.columns([2, 2, 4])
        with col_proc: process_btn = st.button("Process & Extract")
        with col_clear:
            if st.button("🗑️ Clear Files & Output"):
                st.session_state.extract_uploader_key += 1
                st.session_state.latest_extract_output = ""
                st.rerun()
            
        if process_btn:
            if not st.session_state.default_api_key: st.error("Please set your API Key in the Settings menu first.")
            elif uploaded_files and prompt:
                model = configure_gemini()
                if model:
                    with st.spinner("Processing files and extracting data using Gemini... Please wait."):
                        try:
                            uploaded_files = sorted(uploaded_files, key=lambda x: x.name)
                            gemini_contents = []
                            final_prompt = prompt
                            if output_type == "Simple Text": final_prompt += "\n\n[Instruction: Provide the output in plain simple text only.]"
                            elif output_type == "HTML in Code Block": final_prompt += "\n\n[Instruction: Provide the output strictly wrapped inside an HTML ```html code block.]"
                            elif output_type == "Custom Format": final_prompt += f"\n\n[Instruction: Follow this custom format strictly: {custom_format_text}]"
                                
                            gemini_contents.append(final_prompt)
                            
                            for file in uploaded_files:
                                ext = file.name.split('.')[-1].lower()
                                if ext in ['png', 'jpg', 'jpeg']:
                                    img = Image.open(file)
                                    gemini_contents.append(img)
                                elif ext in ['txt', 'html']:
                                    text_data = file.read().decode('utf-8')
                                    gemini_contents.append(f"\n--- Content of {file.name} ---\n{text_data}\n")
                                elif ext == 'pdf':
                                    pdf_bytes = file.read()
                                    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                                    for i in range(len(doc)):
                                        pix = doc.load_page(i).get_pixmap(dpi=200)
                                        img = Image.open(io.BytesIO(pix.tobytes("png")))
                                        gemini_contents.append(img)
                                    doc.close()

                            response = model.generate_content(gemini_contents)
                            st.session_state.latest_extract_output = response.text
                            st.success("Extraction Complete!")
                        except Exception as e:
                            st.error(f"An error occurred during API communication: {e}")
                else: st.error("Failed to load Gemini Model. Check your API key.")
            else: st.warning("Please upload files and enter a prompt.")

        if st.session_state.latest_extract_output:
            response_text = st.session_state.latest_extract_output
            if output_type == "HTML in Code Block":
                with col_down:
                    st.download_button(label="📥 Download HTML File", data=create_html_download_content(response_text), file_name="Extracted_Document.html", mime="text/html")

            tab1, tab2 = st.tabs(["Output", "Raw Format view"])
            with tab1: st.code(response_text, language='html') if output_type == "HTML in Code Block" else st.markdown(response_text)
            with tab2: st.text(response_text)

    # --- CHAT ---
    elif selected == "Chat":
        col_new, col_sel, col_preset = st.columns([1, 2, 2])
        with col_new:
            if st.button("➕ New Chat"):
                st.session_state.chat_counter += 1
                new_chat_name = f"Chat {st.session_state.chat_counter}"
                st.session_state.chat_sessions[new_chat_name] = {"display": [], "api": []}
                st.session_state.current_chat = new_chat_name
                st.session_state.all_chats[st.session_state.default_api_key] = st.session_state.chat_sessions
                save_chats()
                st.rerun()
        with col_sel:
            selected_chat = st.selectbox("Select Session:", list(st.session_state.chat_sessions.keys()), index=list(st.session_state.chat_sessions.keys()).index(st.session_state.current_chat) if st.session_state.current_chat in st.session_state.chat_sessions else 0)
            if selected_chat != st.session_state.current_chat:
                st.session_state.current_chat = selected_chat
                st.rerun()
                
        with col_preset:
            preset_dict_chat = load_preset_prompts()
            selected_preset_chat = st.selectbox("Load Preset Prompt:", list(preset_dict_chat.keys()), key="chat_preset_sel")
        
        st.markdown("---")

        current_chat_data = st.session_state.chat_sessions[st.session_state.current_chat]
        for message in current_chat_data["display"]:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

        with st.expander("📎 Attach Files & Settings", expanded=False):
            chat_files = st.file_uploader("Attach file(s):", type=['pdf', 'html', 'txt', 'png', 'jpg'], accept_multiple_files=True, key=f"chat_upload_{st.session_state.chat_uploader_key}")
            output_type_chat = st.radio("Select Output Format for Chat:", ("Simple Text", "HTML in Code Block", "Default as Gemini", "Custom Format"), horizontal=True)
            custom_format_text_chat = st.text_input("Describe custom format requirements:") if output_type_chat == "Custom Format" else ""

        chat_prompt = None
        
        if selected_preset_chat != "Select a preset prompt...":
            with st.container(border=True):
                edited_prompt = st.text_area("✏️ Edit Preset Prompt before sending:", value=preset_dict_chat[selected_preset_chat], height=150)
                if st.button("🚀 Send Preset Message"):
                    chat_prompt = edited_prompt
        else:
            chat_prompt = st.chat_input("Message Gemini...")
        
        if chat_prompt:
            final_chat_prompt = chat_prompt
            if output_type_chat == "Simple Text": final_chat_prompt += "\n\n[Instruction: Provide output in plain simple text only.]"
            elif output_type_chat == "HTML in Code Block": final_chat_prompt += "\n\n[Instruction: Provide output strictly wrapped inside an HTML code block.]"
            elif output_type_chat == "Custom Format": final_chat_prompt += f"\n\n[Instruction: Follow custom format: {custom_format_text_chat}]"

            user_parts = [final_chat_prompt]
            display_additions = f"\n\n*(Attached {len(chat_files)} file(s))*" if chat_files else ""
            
            if chat_files:
                for chat_file in chat_files:
                    ext = chat_file.name.split('.')[-1].lower()
                    if ext in ['png', 'jpg', 'jpeg']:
                        img = Image.open(chat_file)
                        img.load()
                        user_parts.append(img)
                    elif ext in ['txt', 'html']:
                        user_parts.append(f"\n--- Content of {chat_file.name} ---\n{chat_file.read().decode('utf-8')}\n")
                    elif ext == 'pdf':
                        pdf_bytes = chat_file.read()
                        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                        for i in range(min(5, len(doc))):
                            pix = doc.load_page(i).get_pixmap(dpi=150)
                            img = Image.open(io.BytesIO(pix.tobytes("png")))
                            img.load()
                            user_parts.append(img)
                        doc.close()
            
            st.session_state.chat_sessions[st.session_state.current_chat]["api"].append({"role": "user", "parts": user_parts})
            st.session_state.chat_sessions[st.session_state.current_chat]["display"].append({"role": "user", "content": chat_prompt + display_additions})
            
            with st.chat_message("user"): st.markdown(chat_prompt + display_additions)
            st.session_state.chat_uploader_key += 1

            model = configure_gemini()
            if model:
                with st.chat_message("model"):
                    with st.spinner("Gemini is typing..."):
                        try:
                            response = model.generate_content(st.session_state.chat_sessions[st.session_state.current_chat]["api"])
                            st.markdown(response.text)
                            st.session_state.chat_sessions[st.session_state.current_chat]["api"].append({"role": "model", "parts": [response.text]})
                            st.session_state.chat_sessions[st.session_state.current_chat]["display"].append({"role": "model", "content": response.text})
                            st.session_state.all_chats[st.session_state.default_api_key] = st.session_state.chat_sessions
                            save_chats()
                        except Exception as e:
                            st.error(f"**Error:** {e}")
                            st.session_state.chat_sessions[st.session_state.current_chat]["api"].pop()
                            st.session_state.chat_sessions[st.session_state.current_chat]["display"].pop()
            else: st.error("API key not set. Please update in Settings.")

            if selected_preset_chat != "Select a preset prompt...":
                st.session_state.chat_preset_sel = "Select a preset prompt..."
                st.rerun()

        if current_chat_data["display"] and current_chat_data["display"][-1]["role"] == "model" and output_type_chat == "HTML in Code Block":
            st.download_button(label="📥 Download Last Response as HTML", data=create_html_download_content(current_chat_data["display"][-1]["content"]), file_name="Chat_Response.html", mime="text/html")

    # --- FILE MANAGER ---
    elif selected == "File Manager":
        st.header("🗂️ File Manager")
        
        paths_map = {
            "Images Output": st.session_state.pdf_to_img_dir,
            "Split PDFs": st.session_state.split_pdf_dir,
            "Prompts Import": st.session_state.prompt_import_dir,
            "General Outputs": st.session_state.general_output_dir
        }
        
        unique_paths = {}
        for name, path in paths_map.items():
            if path not in unique_paths: unique_paths[path] = [name]
            else: unique_paths[path].append(name)

        path_list = list(unique_paths.keys())
        
        def render_file_manager_panel(dir_path, labels, panel_idx):
            themes = [
                {"top": "rgba(41, 128, 185, 0.15)",  "bottom": "rgba(41, 128, 185, 0.05)", "border": "rgba(41, 128, 185, 0.5)"}, # Blue
                {"top": "rgba(39, 174, 96, 0.15)",   "bottom": "rgba(39, 174, 96, 0.05)",  "border": "rgba(39, 174, 96, 0.5)"},  # Green
                {"top": "rgba(142, 68, 173, 0.15)",  "bottom": "rgba(142, 68, 173, 0.05)", "border": "rgba(142, 68, 173, 0.5)"}, # Purple
                {"top": "rgba(230, 126, 34, 0.15)",  "bottom": "rgba(230, 126, 34, 0.05)", "border": "rgba(230, 126, 34, 0.5)"}  # Orange
            ]
            theme = themes[panel_idx % 4]

            with st.container(border=True):
                st.markdown(f"""
                <div style="background-color: {theme['top']}; padding: 12px 15px; border-radius: 8px 8px 0 0; border-bottom: 2px solid {theme['border']}; margin-bottom: 15px;">
                    <h4 style="margin: 0px; font-size: 15px; font-weight: bold; color: inherit;">📁 {' & '.join(labels)}</h4>
                    <span style="font-size: 11px; opacity: 0.7;">Path: {dir_path}</span>
                </div>
                """, unsafe_allow_html=True)
                
                col_sort, col_view, col_open = st.columns([2, 2, 1])
                with col_sort:
                    sort_by = st.selectbox("Sort By:", ["Name", "Date Modified", "Size"], key=f"sort_{panel_idx}")
                with col_view:
                    view_mode = st.radio("View:", ["Details", "Tiles"], horizontal=True, key=f"view_{panel_idx}")
                with col_open:
                    st.write("")
                    if st.button("📂 Open", key=f"open_fm_{panel_idx}"): open_folder(dir_path)

                st.markdown(f"<hr style='margin-top: 5px; margin-bottom: 5px; border-top: 2px dashed {theme['border']}; opacity: 0.5;'>", unsafe_allow_html=True)

                st.markdown(f"""
                <div style="background-color: {theme['bottom']}; padding: 10px; border-radius: 6px; border-left: 5px solid {theme['border']}; margin-bottom: 15px;">
                    <span style="font-size: 14px; font-weight: bold; opacity: 0.9;">🗂️ Files & Folders</span>
                </div>
                """, unsafe_allow_html=True)

                try:
                    files = os.listdir(dir_path)
                except:
                    files = []
                    st.error("Directory not found!")

                file_data = []
                for f in files:
                    full_path = os.path.join(dir_path, f)
                    if os.path.isfile(full_path):
                        stat = os.stat(full_path)
                        file_data.append({
                            "Name": f, 
                            "Size": stat.st_size, 
                            "Size_Format": format_size(stat.st_size),
                            "Date": stat.st_mtime,
                            "Date_Format": datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M'),
                            "Path": full_path
                        })

                if sort_by == "Name": file_data.sort(key=lambda x: x["Name"].lower())
                elif sort_by == "Date Modified": file_data.sort(key=lambda x: x["Date"], reverse=True)
                elif sort_by == "Size": file_data.sort(key=lambda x: x["Size"], reverse=True)

                if not file_data:
                    st.info("Folder is empty.")
                    return

                if view_mode == "Details":
                    display_df = [{"Name": f["Name"], "Date Modified": f["Date_Format"], "Size": f["Size_Format"]} for f in file_data]
                    st.dataframe(display_df, use_container_width=True)
                else:
                    tile_cols = st.columns(4)
                    for i, f in enumerate(file_data):
                        with tile_cols[i % 4]:
                            ext = f["Name"].split('.')[-1].lower()
                            if ext in ['png', 'jpg', 'jpeg']:
                                try:
                                    img = Image.open(f["Path"])
                                    img.thumbnail((150, 150))
                                    st.image(img, caption=f["Name"])
                                except: st.markdown(f"📄<br>*{f['Name']}*", unsafe_allow_html=True)
                            else:
                                st.markdown(f"<div style='text-align: center; font-size: 40px;'>📄</div><div style='text-align: center; font-size: 14px;'>{f['Name']}</div>", unsafe_allow_html=True)
                
                st.markdown(f"<hr style='margin-top: 15px; margin-bottom: 10px; border-top: 1px dashed {theme['border']}; opacity: 0.5;'>", unsafe_allow_html=True)
                st.markdown("<span style='font-size: 13px; font-weight: bold;'>⚡ File Actions:</span>", unsafe_allow_html=True)

                file_names = [f["Name"] for f in file_data]
                selected_file_name = st.selectbox("Select File for Action:", ["-- Select --"] + file_names, key=f"sel_{panel_idx}")

                if selected_file_name != "-- Select --":
                    selected_file_info = next(item for item in file_data if item["Name"] == selected_file_name)
                    src_path = selected_file_info["Path"]
                    
                    # --- MOBILE FRIENDLY DOWNLOAD BUTTON IN FILE MANAGER ---
                    with open(src_path, "rb") as dl_file:
                        file_bytes = dl_file.read()
                        st.download_button(label=f"⬇️ Download '{selected_file_name}'", data=file_bytes, file_name=selected_file_name, key=f"dl_btn_{panel_idx}")
                    
                    ac1, ac2, ac3, ac4 = st.columns(4)
                    with ac1:
                        if st.button("📋 Copy", key=f"copy_{panel_idx}"):
                            st.session_state.clipboard = {"path": src_path, "action": "copy"}
                            st.success("Copied to clipboard.")
                    with ac2:
                        if st.button("✂️ Cut", key=f"cut_{panel_idx}"):
                            st.session_state.clipboard = {"path": src_path, "action": "cut"}
                            st.success("Cut to clipboard.")
                    with ac3:
                        if st.button("🗑️ Delete", key=f"del_{panel_idx}"):
                            os.remove(src_path)
                            st.rerun()
                    with ac4:
                        if st.button("✏️ Rename", key=f"renbtn_{panel_idx}"):
                            st.session_state.rename_target = src_path
                            
                    if st.session_state.rename_target == src_path:
                        new_name = st.text_input("Enter new name:", value=selected_file_name, key=f"newname_{panel_idx}")
                        if st.button("Confirm Rename", key=f"confren_{panel_idx}"):
                            new_path = os.path.join(dir_path, new_name)
                            os.rename(src_path, new_path)
                            st.session_state.rename_target = None
                            st.rerun()

                if st.session_state.clipboard["path"]:
                    clip = st.session_state.clipboard
                    clip_name = os.path.basename(clip["path"])
                    if st.button(f"📥 Paste '{clip_name}' Here", key=f"paste_{panel_idx}"):
                        dest_path = os.path.join(dir_path, clip_name)
                        if clip["action"] == "copy": shutil.copy2(clip["path"], dest_path)
                        elif clip["action"] == "cut": 
                            shutil.move(clip["path"], dest_path)
                            st.session_state.clipboard = {"path": None, "action": None}
                        st.rerun()

        st.write("---")
        if len(path_list) == 1:
            render_file_manager_panel(path_list[0], unique_paths[path_list[0]], 0)
        else:
            for i in range(0, len(path_list), 2):
                cols = st.columns(2)
                for j in range(2):
                    if i + j < len(path_list):
                        with cols[j]:
                            render_file_manager_panel(path_list[i+j], unique_paths[path_list[i+j]], i+j)

    # --- SETTINGS ---
    elif selected == "Settings":
        st.header("⚙️ Settings")
        
        st.subheader("1. API Configuration")
        col_key1, col_key2 = st.columns([3, 1])
        with col_key1:
            if st.session_state.api_keys:
                selected_key = st.selectbox("Select Active API Key:", st.session_state.api_keys, 
                                            index=st.session_state.api_keys.index(st.session_state.default_api_key) if st.session_state.default_api_key in st.session_state.api_keys else 0)
                if selected_key != st.session_state.default_api_key:
                    st.session_state.default_api_key = selected_key
                    save_config()
                    st.rerun()
            else: st.warning("No API keys added yet.")

        with col_key2:
            st.write("")
            st.write("")
            if st.session_state.api_keys and st.button("🗑️ Remove Key"):
                st.session_state.api_keys.remove(st.session_state.default_api_key)
                st.session_state.default_api_key = st.session_state.api_keys[0] if st.session_state.api_keys else ""
                save_config()
                st.rerun()

        new_key = st.text_input("Add New API Key:", type="password")
        if st.button("➕ Add Key"):
            if new_key and new_key not in st.session_state.api_keys:
                st.session_state.api_keys.append(new_key)
                st.session_state.default_api_key = new_key
                save_config()
                st.success("API Key added and set as active!")
                st.rerun()
            elif new_key in st.session_state.api_keys:
                st.warning("This key is already added.")
        
        st.markdown("---")
        st.subheader("2. Directory Paths (Cloud/Mobile Safe)")
        st.info("💡 Edit these paths if you want to change internal folder structures. No 'Browse' button is needed on mobile/cloud environments.")
        
        st.session_state.pdf_to_img_dir = st.text_input("Directory for PDF to Images:", value=st.session_state.pdf_to_img_dir)
        st.session_state.split_pdf_dir = st.text_input("Directory for Split PDFs:", value=st.session_state.split_pdf_dir)
        st.session_state.general_output_dir = st.text_input("General Output Directory:", value=st.session_state.general_output_dir)
        st.session_state.prompt_import_dir = st.text_input("Directory for Prompt .txt files:", value=st.session_state.prompt_import_dir)

        st.markdown("---")
        if st.button("Save & Apply Settings"):
            for d in [st.session_state.pdf_to_img_dir, st.session_state.split_pdf_dir, st.session_state.general_output_dir, st.session_state.prompt_import_dir]:
                if not os.path.exists(d): os.makedirs(d)
            save_config()
            st.success("✅ Settings saved successfully! App will remember this for future runs.")

        st.markdown("---")
        st.subheader("3. Backup & Restore Settings")
        col_ex, col_im = st.columns(2)
        
        with col_ex:
            st.write("**Export Settings:**")
            st.write("Download your configurations as a JSON file.")
            if os.path.exists(CONFIG_FILE):
                with open(CONFIG_FILE, "r") as f:
                    config_str = f.read()
                st.download_button("📤 Export Settings (config.json)", data=config_str, file_name="config.json", mime="application/json")
        
        with col_im:
            st.write("**Import Settings:**")
            st.write("Upload a previously saved JSON file to restore settings.")
            uploaded_config = st.file_uploader("Upload config.json", type=['json'], key="config_uploader")
            if uploaded_config is not None:
                if st.button("📥 Import & Apply"):
                    try:
                        new_config = json.load(uploaded_config)
                        with open(CONFIG_FILE, "w") as f:
                            json.dump(new_config, f)
                        st.success("Settings imported successfully! Refreshing...")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Invalid JSON file: {e}")

except Exception as e:
    st.error("An unexpected error occurred during execution!")
    st.code(traceback.format_exc(), language='python')
