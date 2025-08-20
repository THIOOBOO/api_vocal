# streamlit run app_stt.py
import streamlit as st
import speech_recognition as sr
import os, io, json
from datetime import datetime

st.set_page_config(page_title="Reconnaissance vocale", page_icon="🎤")

# ---------- ÉTAT ----------
if "history" not in st.session_state: st.session_state.history = []
if "paused" not in st.session_state: st.session_state.paused = False
if "listening" not in st.session_state: st.session_state.listening = False
if "stopper" not in st.session_state: st.session_state.stopper = None
if "last_error" not in st.session_state: st.session_state.last_error = None
if "r_obj" not in st.session_state: st.session_state.r_obj = None
if "mic_obj" not in st.session_state: st.session_state.mic_obj = None

# ---------- FONCTIONS UTILITAIRES ----------
COMMON_LANGS = {
    "Français (France)": "fr-FR",
    "Anglais (US)": "en-US",
    "Anglais (UK)": "en-GB",
    "Espagnol (Espagne)": "es-ES",
    "Arabe (Maroc)": "ar-MA",
    "Arabe (Arabie Saoudite)": "ar-SA",
    "Wolof (expérimental)": "wo-SN",
}

def explain_exception(e, api_choice):
    msg = str(e)
    # Messages pédagogiques
    hints = []
    if isinstance(e, sr.UnknownValueError):
        hints.append("L'audio n'a pas été compris : bruit, micro trop faible, ou langue non cohérente.")
    elif isinstance(e, sr.RequestError):
        if "recognize_sphinx" in msg or "missing PocketSphinx module" in msg:
            hints.append("Sphinx non installé : `pip install pocketsphinx`.")
        elif "recognize_google" in msg or "Failed to reach Google" in msg:
            hints.append("Connexion internet instable ou quota Google Web atteint.")
        elif "google_cloud" in msg:
            hints.append("Vérifiez les identifiants Google Cloud (JSON) et la variable d'env.")
        elif "ibm" in msg:
            hints.append("Clé IBM/API URL invalides.")
        elif "bing" in msg:
            hints.append("Clé Microsoft Bing invalide ou service obsolète.")
        elif "wit" in msg:
            hints.append("Clé Wit.ai manquante/incorrecte.")
        else:
            hints.append("Vérifiez la connexion internet et les clés API.")
    elif isinstance(e, OSError):
        hints.append("Micro non accessible. Installez PyAudio et choisissez le bon périphérique.")
    else:
        hints.append("Erreur inattendue. Ouvrez la console pour plus de détails.")

    return f"❌ Erreur ({api_choice}) : {msg}\n\nPistes : " + " ".join(f"• {h}" for h in hints)

def recognize_with_api(recognizer, audio, api_choice, language, creds):
    # creds est un dict potentiellement vide avec les clés selon l'API
    if api_choice == "Google (Web)":
        return recognizer.recognize_google(audio, language=language)

    if api_choice == "Sphinx (offline)":
        # nécessite pocketsphinx
        return recognizer.recognize_sphinx(audio, language=language)

    if api_choice == "Google Cloud":
        cj = creds.get("google_cloud_json_str")
        if not cj:
            raise sr.RequestError("Aucun credentials JSON fournis pour Google Cloud.")
        return recognizer.recognize_google_cloud(audio, credentials_json=cj, language=language)

    if api_choice == "IBM Watson":
        apikey = creds.get("ibm_apikey")
        url = creds.get("ibm_url")
        if not apikey or not url:
            raise sr.RequestError("Clé IBM et URL requis.")
        # SpeechRecognition attend username="apikey" + password=api_key
        return recognizer.recognize_ibm(audio, username="apikey", password=apikey, language=language, url=url)

    if api_choice == "Wit.ai":
        key = creds.get("wit_key")
        if not key:
            raise sr.RequestError("Clé Wit.ai requise.")
        return recognizer.recognize_wit(audio, key=key)

    if api_choice == "Microsoft Bing":
        key = creds.get("bing_key")
        if not key:
            raise sr.RequestError("Clé Bing requise.")
        # Bing Speech est ancien, mais encore supporté par SpeechRecognition
        return recognizer.recognize_bing(audio, key=key, language=language)

    # fallback
    return recognizer.recognize_google(audio, language=language)

def transcribe_once(api_choice, language, phrase_time_limit, timeout, creds):
    r = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            st.info("🔊 Ajustement au bruit ambiant…")
            r.adjust_for_ambient_noise(source, duration=0.8)
            st.info("🎙️ Parlez… (enregistrement en cours)")
            audio = r.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
    except Exception as e:
        raise e

    text = recognize_with_api(r, audio, api_choice, language, creds)
    return text

# --------- ÉCOUTE CONTINUE (PAUSE/REPRISE) ---------
# On utilise listen_in_background (thread) du module speech_recognition.
# Le thread continue entre les relances Streamlit ; on contrôle via session_state.

def bg_callback(recognizer, audio):
    try:
        if st.session_state.paused:
            return
        api_choice = st.session_state["api_choice"]
        language = st.session_state["language"]
        creds = st.session_state["creds"]
        text = recognize_with_api(recognizer, audio, api_choice, language, creds)
        st.session_state.history.append(text)
    except Exception as e:
        st.session_state.last_error = explain_exception(e, st.session_state.get("api_choice", "API"))

def start_background(phrase_time_limit):
    try:
        r = sr.Recognizer()
        mic = sr.Microphone()
        with mic as source:
            r.adjust_for_ambient_noise(source, duration=0.8)
        stopper = r.listen_in_background(mic, bg_callback, phrase_time_limit=phrase_time_limit)
        st.session_state.r_obj = r
        st.session_state.mic_obj = mic
        st.session_state.stopper = stopper
        st.session_state.listening = True
    except Exception as e:
        st.session_state.last_error = explain_exception(e, st.session_state.get("api_choice", "API"))

def stop_background(wait=True):
    stopper = st.session_state.stopper
    if stopper is not None:
        try:
            stopper(wait_for_stop=wait)
        except Exception:
            pass
    st.session_state.stopper = None
    st.session_state.listening = False

# ---------- UI ----------
st.title("🎤 Application de Reconnaissance Vocale")

with st.sidebar:
    st.header("⚙️ Réglages")
    api_choice = st.selectbox(
        "API de reconnaissance",
        ["Google (Web)", "Sphinx (offline)", "Google Cloud", "IBM Watson", "Wit.ai", "Microsoft Bing"],
        help="Sphinx fonctionne hors-ligne (installer pocketsphinx). Les autres peuvent nécessiter des clés."
    )
    language_label = st.selectbox("Langue", list(COMMON_LANGS.keys()), index=0)
    custom_lang = st.text_input("Code langue personnalisé (optionnel, ex: 'fr-FR')", value="")
    language = custom_lang.strip() or COMMON_LANGS[language_label]

    # timeouts
    phrase_time_limit = st.slider("Durée max d'une phrase (sec)", 2, 20, 8)
    timeout = st.slider("Timeout d'attente avant parole (sec)", 1, 10, 5)

    # Crédentials selon l'API
    creds = {}
    if api_choice == "Google Cloud":
        gcloud_file = st.file_uploader("Fichier credentials JSON (Google Cloud)", type=["json"])
        if gcloud_file is not None:
            creds_str = gcloud_file.read().decode("utf-8")
            creds["google_cloud_json_str"] = creds_str

    elif api_choice == "IBM Watson":
        creds["ibm_apikey"] = st.text_input("IBM API Key", type="password")
        creds["ibm_url"] = st.text_input("IBM Service URL (ex: https://api.eu-gb.speech-to-text.watson.cloud.ibm.com)")

    elif api_choice == "Wit.ai":
        creds["wit_key"] = st.text_input("Wit.ai Server Access Token", type="password")

    elif api_choice == "Microsoft Bing":
        creds["bing_key"] = st.text_input("Microsoft Bing Speech Key", type="password")

    # Mémoriser pour le callback bg
    st.session_state["api_choice"] = api_choice
    st.session_state["language"] = language
    st.session_state["creds"] = creds

st.subheader("🎛️ Modes d'utilisation")
mode = st.radio("Choisissez un mode :", ["Enregistrement unique", "Écoute continue (Pause/Reprise)"], horizontal=True)

# ---------- MODE 1 : ONE-SHOT ----------
if mode == "Enregistrement unique":
    st.write("Cliquez pour enregistrer **une phrase** puis reconnaître.")
    if st.button("🎙️ Transcrire maintenant"):
        try:
            text = transcribe_once(api_choice, language, phrase_time_limit, timeout, creds)
            st.success(f"✅ Transcription : {text}")
            st.session_state.history.append(text)
        except Exception as e:
            st.error(explain_exception(e, api_choice))

# ---------- MODE 2 : CONTINU ----------
# ---------- MODE 2 : CONTINU (corrigé) ----------
st.subheader("🎛️ Écoute continue (Pause/Reprise simulée)")
if st.session_state.paused:
    st.warning("⏸ En pause")
else:
    if st.button("🎙️ Enregistrer une phrase"):
        try:
            text = transcribe_once(api_choice, language, phrase_time_limit, timeout, creds)
            st.success(f"✅ Transcription : {text}")
            st.session_state.history.append(text)
        except Exception as e:
            st.error(explain_exception(e, api_choice))

# Bouton Pause/Reprise
if st.button("⏸ Pause/Reprendre"):
    st.session_state.paused = not st.session_state.paused
    st.info("Pause activée." if st.session_state.paused else "Reprise.")

# Affichage erreurs
if st.session_state.last_error:
    st.error(st.session_state.last_error)

# ---------- HISTORIQUE & SAUVEGARDE ----------
st.subheader("📝 Historique des transcriptions")
if st.session_state.history:
    for i, line in enumerate(st.session_state.history, 1):
        st.write(f"{i:02d}. {line}")

    full_text = "\n".join(st.session_state.history)
    st.divider()
    st.write("💾 **Sauvegarde**")
    filename = st.text_input("Nom du fichier", value=f"transcription_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
    mode = st.radio("Mode d'écriture", ["Ajouter (append)", "Écraser (overwrite)"], horizontal=True)
    if st.button("Enregistrer sur disque"):
        try:
            fmode = "a" if mode.startswith("Ajouter") else "w"
            with open(filename, fmode, encoding="utf-8") as f:
                f.write(full_text + "\n")
            st.success(f"Fichier enregistré : {filename}")
            with open(filename, "rb") as f:
                st.download_button("Télécharger le fichier", f, file_name=filename)
        except Exception as e:
            st.error(f"Impossible d'enregistrer : {e}")
else:
    st.info("Aucune transcription pour le moment.")

st.caption("Astuce : si Sphinx échoue, installez `pocketsphinx`. Sur Windows, PyAudio peut nécessiter une roue binaire précompilée.")
