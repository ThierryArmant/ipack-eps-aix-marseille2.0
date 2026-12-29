from pathlib import Path
from sheet_trace import make_trace_payload
from question_normalization import normalise_question
import academie
import knowledge_catalog
import source_scope
import evidence_logic
import documentary_review
import response_controls
import response_cache
import hub_session
import tutorial_links
from navigation_help import offer_navigation_help, documented_navigation_help

# Les modules sont importés normalement ; Streamlit invalide les imports au redéploiement.
# Ne pas appeler importlib.reload depuis plusieurs sessions concurrentes.
# Pipeline documentaire : transmission compacte des preuves et réparation depuis les sources.
from hub_session import select_module, select_public, allowed_modules, public_label, new_question, ready_for_question
from guided_navigation import suggested_entries
from tutorial_links import supporting_tutorials
from response_controls import suggested_tab
from documentary_review import review_exam_answer, render_exam_fallback, mark_excerpt, TracedLLM, usage_summary
from academie import academy_context, request_academy, ACADEMIES, AIX, note_academie, avertissement_reponse_directe, adresse_assistance, titres_aix
import json
import base64
import datetime
import os
import re
import smtplib
import unicodedata
import requests
from knowledge_catalog import catalog, document_records, fingerprint, incompatible, clarification, reference_notice, has_text_reference, obsolete_reference, section_scopes, passage_key, documented_response, effective_context
from response_controls import complete_gt_shn_conditions, documented_dnb_dispense, reference_url, constrain_santorin_unlock, prevent_invented_gt_medical_sequence, clean_video_placeholders
import streamlit as st
from email.mime.text import MIMEText
from llama_index.core import Document, Settings, VectorStoreIndex
from llama_index.embeddings.openai import OpenAIEmbedding
from llama_index.llms.openai import OpenAI

# ======================================================================
# 🔧 OUTILS DE NORMALISATION ET DE DÉTECTION DE MOTS-CLÉS
# ======================================================================
def normaliser(txt):
    """Minuscule + suppression des accents (é -> e, ù -> u, etc.)."""
    txt = unicodedata.normalize("NFD", txt.lower())
    return "".join(c for c in txt if unicodedata.category(c) != "Mn")


def contient(txt, motifs):
    """True si au moins un motif (expression régulière) est trouvé dans txt."""
    return any(re.search(m, txt) for m in motifs)


def demande_contenu_didactique(p_norm):
    """Demande de fiche didactique ou de contenu de séance, que le hub ne produit pas (10 novembre 2026)."""
    return (
        contient(p_norm, [
            r"fiches? (?:didactiques?|pedagogiques?|de seances?|de cycles?)",
            r"contenus? (?:de |d.)?(?:seances?|cycles?|didactiques?|pedagogiques?|d.enseignement)",
            r"\bcontenus? (?:en|pour) (?!l.?ipack|ipack|cyclades|santorin)",
            r"(?:fais|faire|propose|proposer|donne|donner|prepare|preparer|construi\w*|redige\w*|cree\w*|ecri\w*)(?:[ -]?moi)? (?:un|une|des|mes) (?:cycles?|seances?|situations? d.apprentissage|echauffements?|progressions?|sequences? d.enseignement|exercices?)",
            r"\bquels? (?:exercices?|situations? d.apprentissage|echauffements?)\b",
            r"\bcomment enseigner\b",
            r"\bplan de seance\b|\bderoule\w* de seance\b",
        ])
        and not contient(p_norm, [
            r"bless", r"accident", r"securit", r"responsab", r"surveill", r"assuranc", r"plainte", r"juridi",
            r"inapt", r"dispens", r"certificat", r"\bpai\b", r"handicap", r"sortie", r"transport",
            r"\bbac\b", r"\bcap\b", r"\bccf\b", r"examen", r"epreuve", r"protocole", r"referentiel",
            r"ipack", r"santorin", r"cyclades", r"\bgroupes?\b", r"\bsaisi",
        ])
    )

def demande_preparation_concours(p_norm):
    """Préparation d'un concours (épreuves, programme, sujets, méthode) : hors des bases du hub depuis la neutralisation
    de data/bibli_concours à la demande des IPR (18 novembre 2026). Les conditions d'accès restent traitées."""
    return (
        contient(p_norm, [r"\bcapeps\b", r"\bcafep\b", r"agregation", r"\bcrpe\b", r"\bconcours\b(?! (?:post.?bac|d.entree|general))"])
        and contient(p_norm, [
            r"\bprepar\w*", r"\brevis\w*", r"\bconnaitre\b", r"\bconnaissances?\b", r"\breussir\b", r"\bprogramme\b",
            r"\bepreuves?\b", r"\bsujets?\b", r"\boral\b", r"\becrit\b", r"\bmethod\w*", r"bibliograph\w*", r"\blectures?\b",
            r"\bdissertation\b", r"\blecon\b", r"\bnotions?\b", r"\bquoi (?:apprendre|travailler)\b",
        ])
        and not contient(p_norm, [
            r"peut.?(?:il|elle|on)", r"\bpuis.?je\b", r"conditions?", r"diplome", r"\blicence\b", r"\bmaster\b", r"bac ?\+",
            r"inscri", r"\bacces\b", r"eligib", r"\bl3\b", r"\bm[12]\b", r"stagiaire", r"titularis", r"contractuel",
            r"eleve", r"\bccf\b", r"santorin", r"cyclades", r"ipack",
        ])
    )

def contient_mot_cle(texte, mots):
    """
    Recherche de mots-clés sans faux positifs :
    - les mots courts (3 caractères ou moins : ps, ms, cp, cap, bac, loi, eps...)
      doivent être des mots entiers (évite que "ps" matche "temps" ou "cap" matche "capacité") ;
    - les mots plus longs sont cherchés en sous-chaîne (tolère pluriels et variantes).
    """
    for m in mots:
        if len(m) <= 3:
            if re.search(r"(?<!\w)" + re.escape(m) + r"(?!\w)", texte):
                return True
        elif m in texte:
            return True
    return False


# ======================================================================
# 📊 CONFIGURATION GOOGLE SHEETS LOGS (QUESTIONS HUB)
# ======================================================================
WEBHOOK_URL = (
    "https://script.google.com/macros/s/AKfycbyVq8_DCLnAyrr7xEUw1Xbdze0Lm1S-P6RHlXJPE2CmaBD39lpFfQjpuHQhxmL0z3bJ/exec"
)


def _texte_simple_pour_journal(texte):
    """Retire la mise en forme (balises HTML, gras Markdown) pour que la réponse soit lisible dans le Google Sheet."""
    import re as _re, html as _html
    t = str(texte or "")
    t = _re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h[1-6]>|</div>", "\n", t)
    t = _re.sub(r"(?i)<li[^>]*>", "- ", t)
    t = _re.sub(r"<[^>]+>", "", t)
    t = t.replace("**", "").replace("`", "")
    t = _html.unescape(t)
    t = _re.sub(r"[ \t]+\n", "\n", t)
    t = _re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def log_interaction(question, reponse, mode="", contexte="", niveau="", usage=None, academie="", version="", trace_fields=None):
    reponse = _texte_simple_pour_journal(reponse)
    usage = usage or {}
    payload = {
        "question": question, 
        "reponse": reponse,
        "mode": mode,
        "contexte": contexte,
        "niveau": niveau,
        # Champs ajoutés en fin de ligne : le script de la feuille les écrit s'il les connaît.
        "academie": academie,
        "version": version,
        "appels_ia": usage.get("calls", ""),
        "jetons_entree": usage.get("input_tokens", ""),
        "jetons_sortie": usage.get("output_tokens", ""),
        "duree_ia_s": usage.get("duration_seconds", ""),
        "modeles_ia": ", ".join(usage.get("models", [])),
        "secours_gpt": "oui" if usage.get("fallback_used") else "",
        "cache": "oui" if usage.get("cache_hit") else ""
    }
    payload.update(trace_fields or {})
    try:
        result = requests.post(WEBHOOK_URL, json=payload, timeout=10)
        result.raise_for_status()
        if trace_fields:
            try:
                receipt = result.json()
            except ValueError:
                receipt = {}
            if not receipt.get("trace_saved") or receipt.get("id_essai") != trace_fields["id_essai"]:
                print("Journal : réception de la trace non confirmée (script Google à vérifier).")
    except Exception as e:
        print(f"Erreur de log Google Sheet : {e}")


# ======================================================================
# 🛡️ CONTOURNEMENT NLTK & IMPORT TAVILY
# ======================================================================
import nltk
import html as html_lib

try:
    nltk_data_dir = os.path.join(os.path.expanduser("~"), "nltk_data")
    os.makedirs(nltk_data_dir, exist_ok=True)
    nltk.data.path.append(nltk_data_dir)
    os.environ.setdefault("NLTK_DATA", nltk_data_dir)
    # Secours joint au dépôt (20/11/2026) : sans réseau au démarrage, la liste des mots vides manquait
    # et l'indexation plantait (« Resource stopwords not found »). Placé en dernier : un téléchargement réussi prime.
    nltk.data.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "nltk_data_secours"))
    # Les versions récentes de NLTK cherchent « punkt_tab » (et non plus « punkt ») : sans lui,
    # erreur « Resource punkt_tab not found » au découpage des textes. Chaque ressource séparément :
    # un échec n'empêche pas les autres.
    for _ressource in ("punkt", "punkt_tab", "stopwords"):
        try:
            nltk.download(_ressource, download_dir=nltk_data_dir, quiet=True)
        except Exception:
            pass
except Exception:
    pass

try:
    from tavily import TavilyClient
except ImportError:
    TavilyClient = None

# ======================================================================
# 🚀 ZONE 1 : LE RÉPERTOIRE DES VIDÉOS (CONSTANTE GLOBALE)
# ======================================================================
# Liens vérifiés le 04/11/2026 (pole-examens : 404 remplacés par les vidéos liées dans « iPackEPS Nouveautés 2026-2027 »).
# Pas de vidéo officielle pour le glisser-déposer ni pour l'import automatique des élèves.
# NB : "Import_automatique_eleves.mp4" est cité dans certains textes ci-dessous
# mais n'a pas encore d'URL dans ce dictionnaire. Ajoutez la ligne suivante
# quand vous aurez le lien :
#     "Import_automatique_eleves.mp4": "https://...",
VIDEOS_TUTOS = {

    "Manipulations_Nouvelle_Annee_iPackEPS.mp4": "https://youtu.be/do_8PVQDuqE",
    "import_eleves_pronote.mp4": "https://www.youtube.com/watch?v=RlScDjd8kHk",
    "Configurer_Classes_Sports_Etudes.mp4": "https://youtu.be/AEXIn3d6K6U",
    "Configuration_classes_import_eleves.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Configuration_classes_import_eleves.mp4",
    "affecter_eleves_dans_groupes.mp4": "https://pole-examens.github.io/tutoriels-examens/res/affecter_eleves_dans_groupes.mp4",
    "Generer_importer_fichier_groupes_cyclades.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Generer_importer_fichier_groupes_cyclades.mp4",
    "verification_affectation_protocoles_cyclades.mp4": "https://pole-examens.github.io/tutoriels-examens/res/verification_affectation_protocoles_cyclades.mp4",
    "creer_convocations_enseignants.mp4": "https://pole-examens.github.io/tutoriels-examens/res/creer_convocations_enseignants.mp4",
    "Distribution_lots_santorin.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Distribution_lots_santorin.mp4",
    "Distribution_manuelle_lots_santorin.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Distribution_manuelle_lots_santorin.mp4",
    "Saisie_notes_Santorin.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Saisie_notes_Santorin.mp4",
    "Verrouiller_lot_santorin.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Verrouiller_lot_santorin.mp4",
    "Deverrouiller_lots_santorin.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Deverrouiller_lots_santorin.mp4",
    "Ajouter_evaluateur_lot_santorin.mp4": "https://pole-examens.github.io/tutoriels-examens/res/Ajouter_evaluateur_lot_santorin.mp4",
    "Protocoles_adaptes_iPackEPS.mp4": "https://youtu.be/CUybrlkTtJ0",
    "Extraction_notes_Santorin.mp4": "https://youtu.be/KooSwcy4gAA",
    "Configuration_classes_import_eleves.mp4": "https://www.youtube.com/watch?v=tu8J1RBUTwk",
    "Actualisation_equipe_classes.mp4": "https://www.youtube.com/watch?v=tu8J1RBUTwk",
    "Gestion_inventaire_EPI_photos.mp4": "https://www.youtube.com/watch?v=dpijdybbbWo",
    "Controle_dates_CM_CAHPN.mp4": "https://www.youtube.com/watch?v=YjvU7KCuJpk",
    "Export_zip_documents_certificatifs.mp4": "https://www.youtube.com/watch?v=JQn0PDEmzNY",
    "Evolution_et_fermeture_SSS.mp4": "https://youtu.be/7yr1bFlvlFg",
    "Signature_chef_etablissement_SSS.mp4": "https://youtu.be/7yr1bFlvlFg",
    "Export_profs_externes_cyclades.mp4": "https://youtu.be/dMtoZtJIjDM",
    "Rapport_etat_serveurs.mp4": "https://www.youtube.com/watch?v=RDcV8wbe5ng",
    "Configuration_modules_SSS.mp4": "https://youtu.be/1EothsjU1Kc",
    "Depot_referentiels_iPackEPS.mp4": "https://youtu.be/T_-j01ovoA4",
    "Supprimer_apsas_non_certificatives.mp4": "https://youtu.be/ksCcLEe2lP8",
    "Saisie_protocoles_iPackEPS.mp4": "https://youtu.be/Bq7_ooQuZtU",
    "EDT_Introduction.mp4": "https://youtu.be/uCF9kxUDaI8",
    "EDT_Creation_Suppression.mp4": "https://youtu.be/8pHcZ4gw6go",
    "EDT_Semaines_A_B.mp4": "https://youtu.be/zi7K-hkYzig",
    "EDT_Verification_Alertes.mp4": "https://youtu.be/vnY5hfKzN08",
    "Gestion_remplacements.mp4": "https://youtu.be/C3gSSacJxNo",
    "Etablissements_etrangers_AEFE.mp4": "https://youtu.be/x8DzrCRL_D8",
    "Gestion_dossier_APPN.mp4": "https://youtu.be/RUlrS0a1YA0",
    "Gestion_groupes_iPackEPS.mp4": "https://youtu.be/4mqx_sWqSbE",
    "Sequences_apprentissage_groupes.mp4": "https://youtu.be/y4Woi0RY50I",
    "Apsa_certificatives_CAP.mp4": "https://youtu.be/zypGSbpJFnU",
    "Declaration_projet_APPN.mp4": "https://youtu.be/f_BVPpLeC8w",
    "Validation_chef_APPN.mp4": "https://youtu.be/2iSTkzR0fns",
    # --- NOUVEAUX TUTOS INTÉGRÉS DEPUIS LA DOCUMENTATION CRÉTEIL ---
    "Depot_documents_commission.mp4": "https://youtu.be/FZ1KSuuKkEA",
    "Proposer_dossier_commission.mp4": "https://youtu.be/JmhwQNyagOI",
    "Demande_ouverture_SSS.mp4": "https://youtu.be/FUJzYLskCGQ",
    "Projet_annuel_SSS.mp4": "https://youtu.be/SizZ4vGQ4nU",
    "Bilan_annuel_SSS.mp4": "https://youtu.be/iH54YEF_2XY",
    "Export_eleves_cyclades.mp4": "https://youtu.be/4ZsuQi_YoMs",  # YoOC_CdOQ_I est la vidéo « se connecter à Cyclades », pas l'export
    "Controler_reaffecter_protocoles_cyclades.mp4": "https://youtu.be/0njoZigh_5w",
    "Creer_protocole_cours_annee.mp4": "https://youtu.be/57xZDq_vyDE",
    "Deplacer_eleves_lots_santorin.mp4": "https://youtu.be/WKbg51eUQVs",
    "Attribuer_second_correcteur_santorin.mp4": "https://youtu.be/fmMl82KkZt4",
    "Gestion_cas_exceptionnels_santorin.mp4": "https://youtu.be/E2VMoq7sLgI",
    "Export_fichier_notes_santorin.mp4": "https://youtu.be/KooSwcy4gAA",
    "Extraire_liste_inaptes_santorin.mp4": "https://youtu.be/3ThO5nLNzJg",
}

# ======================================================================
# 1. CONFIGURATION DE L'APPLICATION
# ======================================================================
st.set_page_config(
    page_title="HUB IA EPS | iPackEPS, Examens et Réglementation",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# --- INJECTION CSS POUR HARMONISER LES BULLES DE CHAT ---
st.markdown("""
<style>
/* Cibler toutes les bulles de chat (Utilisateur et IA) pour harmoniser le fond */
div[data-testid="stChatMessage"] {
    background-color: rgba(45, 45, 45, 0.85) !important; /* Couleur sombre translucide */
    color: white !important; /* Texte en blanc */
    border-radius: 10px; /* Bords arrondis */
    padding: 15px; /* Espace à l'intérieur de la bulle */
}

/* Forcer le texte de la question de l'utilisateur en blanc */
div[data-testid="stChatMessage"] p {
    color: white !important;
}
</style>
""", unsafe_allow_html=True)

# ======================================================================
# 2. GESTION DE LA MÉMOIRE ET DU COMPTEUR DE VISITES & ÉTATS DE VALIDATION
# ======================================================================
if "messages_hub" not in st.session_state:
    st.session_state.messages_hub = []
# iPackEPS est sélectionné par défaut (bouton en vert) ; l'utilisateur peut choisir un autre contexte.
if "active_module" not in st.session_state:
    st.session_state.active_module = "ipack"
if "niveau_actif_form" not in st.session_state:
    st.session_state.niveau_actif_form = None
if "contexte_valide" not in st.session_state:
    st.session_state.contexte_valide = True
if "public_valide" not in st.session_state:
    st.session_state.public_valide = False
if "is_admin" not in st.session_state:
    st.session_state.is_admin = False
if "reset_steps" not in st.session_state:
    st.session_state.reset_steps = False
# Les anciennes sessions ne doivent pas réutiliser une question ou réponse passée.
if st.session_state.pop("relance_ctx", None) is not None:
    st.session_state.pop("current_prompt", None)
st.session_state.pop("dernier_echange", None)

# Migration des anciennes sessions : ne plus effacer les choix après une réponse.
st.session_state.reset_steps = False


def incrementer_et_obtenir_visites():
    fichier_compteur = "compteur_visites.txt"
    if not os.path.exists(fichier_compteur):
        try:
            with open(fichier_compteur, "w", encoding="utf-8") as f:
                f.write("1")
            return 1
        except Exception:
            return 1

    try:
        with open(fichier_compteur, "r", encoding="utf-8") as f:
            valeur = int(f.read().strip())

        if "visite_comptabilisee" not in st.session_state:
            valeur += 1
            with open(fichier_compteur, "w", encoding="utf-8") as f:
                f.write(str(valeur))
            st.session_state.visite_comptabilisee = True

        return valeur
    except Exception:
        return 1


nb_visites_reel = incrementer_et_obtenir_visites()

# ======================================================================
# 3. INTERFACE GRAPHIQUE ET CHARGEMENT LOCAL DES IMAGES (BASE64)
# ======================================================================
@st.cache_data(show_spinner=False)
def get_base64_image(image_path):
    # En cache : sans cela, chaque rafraîchissement relisait et réencodait les images (plusieurs Mo).
    if os.path.exists(image_path):
        with open(image_path, "rb") as f:
            data = f.read()
        return base64.b64encode(data).decode()
    return ""

img_gauche = get_base64_image("image_7.png")
img_droite = get_base64_image("logo_droite_hub.jpg")  # image_5.png allégée (affichée en 55 px)
img_fond = get_base64_image("fond_hub.jpg")  # image_8.png allégée (6 Mo -> fond 1920 px)

css_pur = f"""
    <style>
    .santorin-card, .santorin-card *, .general-card, .general-card *, .securite-card, .securite-card * {{ 
        color: #FFFFFF !important;  
    }}

    .block-container {{ 
        padding-top: 0.5rem !important; 
        padding-bottom: 2rem !important; 
        padding-left: 1.5rem !important; 
        padding-right: 1.5rem !important; 
        max-width: 920px !important; 
    }}
    
    .stApp {{ background-image: url('data:image/jpeg;base64,{img_fond}') !important; background-size: cover !important; background-attachment: fixed !important; }}
    header[data-testid="stHeader"] {{ display: none !important; }}
    /* Masquer l'aide automatique en anglais sous le champ de question. */
    [data-testid="stTextInput"] [data-testid="InputInstructions"] {{ display: none !important; }}
    
    .hub-header {{ 
        background-color: #1E293B; 
        display: flex; 
        justify-content: space-between; 
        align-items: center; 
        padding: 10px 20px; 
        height: 85px !important; 
        margin-bottom: 15px !important; 
        border-radius: 8px; 
        box-shadow: 0px 4px 10px rgba(0,0,0,0.3); 
    }}
    
    .hub-title {{
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        text-align: center;
        flex-grow: 1;
    }}
    
    .title-row {{
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 15px;
        position: relative;
    }}
    /* Le compteur ne décale pas le titre : il se place à droite, hors du centrage. */
    .title-row .badge-visiteur {{
        position: absolute;
        left: calc(100% + 15px);
        white-space: nowrap;
    }}
    
    .title-row h1 {{ 
        color: white !important; 
        margin: 0 !important; 
        font-size: 28px !important; 
        font-weight: 800 !important; 
        line-height: 1.2 !important;
        letter-spacing: 0.5px;
    }}
    
    .badge-visiteur {{ 
        background-color: rgba(16, 185, 129, 0.2) !important; 
        color: #10B981 !important; 
        border: 1px solid rgba(16, 185, 129, 0.45) !important; 
        padding: 3px 12px !important; 
        border-radius: 20px !important; 
        font-size: 13px !important; 
        font-weight: 800 !important; 
        font-family: monospace !important;
    }}
    
    .hub-title p {{ 
        color: #94A3B8 !important; 
        margin: 0 !important; 
        margin-top: -1px !important; 
        font-size: 13px !important; 
        text-transform: uppercase; 
        font-weight: bold !important;
    }}

    .column-title-top {{ 
        color: #FFFFFF; 
        text-align: center; 
        margin-bottom: 12px !important; 
        background-color: rgba(15, 23, 42, 0.88); 
        backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-top: 3px solid #38BDF8;
        border-radius: 12px !important; 
        padding: 10px 12px; 
        box-shadow: 0px 6px 18px rgba(0,0,0,0.35); 
    }}

    /* Étapes : même encart sombre translucide, une couleur par étape (1 bleu, 2 ambre, 3 vert) */
    .hub-step {{
        display: flex; align-items: center; gap: 12px;
        background: rgba(15, 23, 42, 0.88);
        backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 12px; padding: 12px 16px; margin: 14px 0 10px 0;
        box-shadow: 0px 6px 18px rgba(0,0,0,0.35);
    }}
    .hub-step-num {{
        flex: 0 0 34px; height: 34px; border-radius: 50%;
        display: inline-flex; align-items: center; justify-content: center;
        font-weight: 900; font-size: 16px; color: #0F172A;
    }}
    .hub-step-title {{ color: #FFFFFF; font-weight: 800; font-size: 15px; letter-spacing: 0.3px; }}
    .hub-step-sub {{ color: #CBD5E1; font-size: 12.5px; margin-top: 2px; }}
    .hub-step-cyan {{ border-left: 5px solid #38BDF8; }}
    .hub-step-cyan .hub-step-num {{ background: #38BDF8; }}
    .hub-step-amber {{ border-left: 5px solid #F59E0B; }}
    .hub-step-amber .hub-step-num {{ background: #F59E0B; }}
    .hub-step-green {{ border-left: 5px solid #10B981; }}
    .hub-step-green .hub-step-num {{ background: #10B981; }}

    /* Parcours : les trois étapes dans un seul panneau */
    .st-key-parcours {{
        background: rgba(15, 23, 42, 0.88);
        backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 16px; padding: 6px 16px 12px 16px; margin: 12px 0 16px 0;
        box-shadow: 0px 8px 24px rgba(0,0,0,0.4);
        gap: 0 !important;
    }}
    div[class*="st-key-etape"] {{
        border-radius: 12px; padding: 4px 12px 12px 12px; margin: 4px 0;
        border-bottom: 1px solid rgba(148, 163, 184, 0.15);
    }}
    div[class*="st-key-etape3"] {{ border-bottom: none; }}
    div[class*="st-key-etape"] .hub-step {{
        background: transparent; border: none; box-shadow: none; backdrop-filter: none;
        padding: 8px 0 4px 0; margin: 4px 0 6px 0;
    }}
    div[class*="_active"][class*="st-key-etape1"] {{ background: rgba(56, 189, 248, 0.08); box-shadow: inset 4px 0 0 #38BDF8; }}
    div[class*="_active"][class*="st-key-etape2"] {{ background: rgba(245, 158, 11, 0.08); box-shadow: inset 4px 0 0 #F59E0B; }}
    div[class*="_active"][class*="st-key-etape3"] {{ background: rgba(16, 185, 129, 0.08); box-shadow: inset 4px 0 0 #10B981; }}
    div[class*="_verrou"][class*="st-key-etape"] {{ opacity: 0.45; }}
    .hub-champ-verrou {{
        background: rgba(248, 250, 252, 0.85); border-radius: 10px; padding: 11px 12px;
        color: #64748B; font-size: 13.5px; margin: 4px 0 6px 0;
    }}
    .hub-field {{
        color: #FDE68A; font-weight: 800; font-size: 12.5px; text-transform: uppercase;
        letter-spacing: 0.6px; margin: 8px 0 4px 2px;
    }}
    div[class*="st-key-etape2"] div[data-baseweb="select"] > div {{
        background-color: #F8FAFC !important; border: 2px solid rgba(245, 158, 11, 0.55) !important;
        border-radius: 10px !important; min-height: 44px;
    }}
    div[class*="st-key-etape2"] div[data-baseweb="select"] * {{ color: #0F172A !important; font-weight: 600; }}
    div[class*="st-key-etape2"] div[data-testid="stRadio"] {{
        background-color: rgba(30, 41, 59, 0.7) !important; border: 1px solid rgba(148, 163, 184, 0.25) !important;
        border-radius: 10px !important; box-shadow: none; margin-bottom: 4px !important;
    }}

    /* Messages d'aide : lisibles sur la photo, sans fond criard */
    .hub-hint {{
        background: rgba(15, 23, 42, 0.86);
        backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
        border-radius: 12px; padding: 12px 16px; margin: 10px 0 12px 0;
        color: #F1F5F9; font-size: 13.5px; line-height: 1.5; text-align: center;
        box-shadow: 0px 4px 14px rgba(0,0,0,0.3);
    }}
    .hub-hint strong {{ color: #FFFFFF; }}
    .hub-hint-amber {{ border: 1px solid rgba(245, 158, 11, 0.55); border-left: 5px solid #F59E0B; }}
    .hub-hint-cyan {{ border: 1px solid rgba(56, 189, 248, 0.55); border-left: 5px solid #38BDF8; }}
    .column-title-top .instruction {{ 
        font-size: 13px !important; 
        font-weight: 800 !important; 
        text-transform: uppercase; 
        color: #FFFFFF !important; 
        display: block; 
        margin-bottom: 3px;
    }}
    .column-title-top .mode-actuel {{ 
        font-size: 14px !important; 
        font-weight: 800 !important; 
        color: #FFFFFF !important; 
        display: block; 
    }}

    button[kind="secondary"] {{ 
        background-color: #1E293B !important; 
        color: #FFFFFF !important; 
        border: 1px solid #334155 !important; 
        border-radius: 8px !important; 
        font-size: 13px !important; 
        font-weight: 800 !important; 
        height: 55px !important; 
        display: inline-flex !important; 
        align-items: center !important; 
        justify-content: center !important; 
        text-align: center !important; 
    }}

    button[kind="primary"] {{ 
        background-color: #10B981 !important; 
        color: #FFFFFF !important; 
        border: 1px solid #059669 !important; 
        border-radius: 8px !important; 
        font-size: 13px !important; 
        font-weight: 800 !important; 
        box-shadow: 0px 0px 15px rgba(16, 185, 129, 0.4) !important; 
        height: 55px !important; 
        display: inline-flex !important; 
        align-items: center !important; 
        justify-content: center !important; 
        text-align: center !important; 
    }}
    
    /* Appel au guidage : style limité à son encadré. */
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] details {{
        background: #0F273B !important;
        border: 2px solid #38BDF8 !important;
        border-left: 7px solid #38BDF8 !important;
        border-radius: 10px !important;
        box-shadow: 0 4px 12px rgba(0,0,0,0.3);
    }}
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] summary,
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] summary:hover,
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] details[open] > summary {{
        padding: 16px !important;
        cursor: pointer;
        /* Fond foncé forcé : Streamlit éclaircit l'en-tête ouvert ou survolé, le titre blanc devenait illisible. */
        background: #0F273B !important;
        border-radius: 8px !important;
    }}
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] summary svg {{
        fill: #FFFFFF !important;
        color: #FFFFFF !important;
    }}
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] summary p {{
        color: #FFFFFF !important;
        font-size: 17px !important;
        font-weight: 750 !important;
    }}
    /* Étapes du pas à pas, sous-menus et légendes : en blanc pour rester lisibles sur fond sombre */
    div[class*="st-key-guide_callout_"] div[data-testid="stMarkdownContainer"] p,
    div[class*="st-key-guide_callout_"] div[data-testid="stMarkdownContainer"] strong,
    div[class*="st-key-guide_callout_"] div[data-testid="stCaptionContainer"],
    div[class*="st-key-guide_callout_"] div[data-testid="stWidgetLabel"] p,
    div[class*="st-key-guide_callout_"] div[role="radiogroup"] label p {{
        color: #FFFFFF !important;
    }}
    /* Boutons du guide (fond clair) : texte foncé, sinon blanc sur blanc */
    div[class*="st-key-guide_callout_"] div[data-testid="stLinkButton"] div[data-testid="stMarkdownContainer"] p,
    div[class*="st-key-guide_callout_"] div[data-testid="stButton"] div[data-testid="stMarkdownContainer"] p,
    div[class*="st-key-guide_callout_"] div[data-testid="stLinkButton"] a,
    div[class*="st-key-guide_callout_"] div[data-testid="stButton"] button {{
        color: #0F273B !important;
    }}
    div[class*="st-key-guide_callout_"] div[data-testid="stLinkButton"] a,
    div[class*="st-key-guide_callout_"] div[data-testid="stButton"] button {{
        background: #FFFFFF !important;
        border: 1px solid #38BDF8 !important;
    }}
    /* Intitulé d'étape cliquable (ouvre la vidéo) : surligné */
    div[class*="st-key-guide_callout_"] div[class*="_video"] button {{
        background: #38BDF8 !important;
        border: 2px solid #7DD3FC !important;
        justify-content: flex-start !important;
    }}
    div[class*="st-key-guide_callout_"] div[class*="_video"] button div[data-testid="stMarkdownContainer"] p {{
        color: #0F273B !important;
        font-weight: 700 !important;
    }}
    div[class*="st-key-guide_callout_"] div[data-testid="stExpander"] summary:hover {{
        background: #16405A !important;
    }}

    /* Notice RGPD : encart contrasté, lisible sur la photo de fond */
    .st-key-notice_rgpd div[data-testid="stExpander"] details {{
        background-color: rgba(15, 23, 42, 0.92) !important;
        backdrop-filter: blur(12px);
        border: 1px solid #334155 !important;
        border-left: 6px solid #38BDF8 !important;
        border-radius: 8px !important;
        box-shadow: 0px 4px 10px rgba(0,0,0,0.4);
    }}
    .st-key-notice_rgpd div[data-testid="stExpander"] summary {{
        padding: 12px 16px !important;
    }}
    .st-key-notice_rgpd div[data-testid="stExpander"] summary,
    .st-key-notice_rgpd div[data-testid="stExpander"] summary p,
    .st-key-notice_rgpd div[data-testid="stExpander"] summary svg {{
        color: #FFFFFF !important;
        fill: #FFFFFF !important;
        font-size: 16px !important;
        font-weight: 700 !important;
    }}
    .st-key-notice_rgpd div[data-testid="stExpander"] summary:hover p {{
        color: #38BDF8 !important;
    }}

    div[data-testid="stRadio"] {{
        background-color: rgba(15, 23, 42, 0.9) !important;
        border: 1px solid #334155 !important;
        border-radius: 8px !important;
        padding: 12px 15px !important;
        margin-bottom: 12px !important;
        box-shadow: 0px 4px 10px rgba(0,0,0,0.4);
    }}

    div[data-testid="stRadio"] > label {{
        color: #FFFFFF !important;
        font-weight: 700 !important;
        font-size: 13px !important;
        margin-bottom: 8px !important;
    }}

    div[data-testid="stRadio"] div[role="radiogroup"] label p, 
    div[data-testid="stRadio"] div[role="radiogroup"] label span, 
    div[data-testid="stRadio"] div[role="radiogroup"] label {{
        color: #FFFFFF !important;
        font-weight: 600 !important;
        font-size: 13.5px !important;
    }}
    
    .santorin-card, .general-card, .securite-card {{ 
        background-color: rgba(15, 23, 42, 0.45) !important; 
        backdrop-filter: blur(12px) !important; 
        -webkit-backdrop-filter: blur(12px) !important; 
        padding: 18px; 
        border-radius: 8px; 
        margin-bottom: 16px; 
        line-height: 1.6 !important;
    }}
    .santorin-card {{ border-left: 6px solid #38BDF8 !important; }} 
    .general-card {{ border-left: 6px solid #10B981 !important; }} 
    .securite-card {{ border-left: 6px solid #FF9F43 !important; }} 
    
    .santorin-card h3, .general-card h3, .securite-card h3 {{ 
        color: #38BDF8 !important; 
        font-size: 16px !important; 
        margin-top: 14px !important; 
        margin-bottom: 8px !important; 
        font-weight: 800 !important; 
        text-transform: uppercase; 
    }}
    .general-card h3 {{ color: #10B981 !important; }} 
    .securite-card h3 {{ color: #FF9F43 !important; }} 

    .santorin-card ul, .general-card ul, .securite-card ul,
    .santorin-card ol, .general-card ol, .securite-card ol {{
        margin-top: 6px !important;
        margin-bottom: 10px !important;
        padding-left: 22px !important;
    }}
    .santorin-card li, .general-card li, .securite-card li {{
        margin-bottom: 7px !important;
        line-height: 1.5 !important;
    }}

    .law-highlight {{ 
        background-color: rgba(255, 176, 32, 0.12) !important; 
        color: #FFB020 !important; 
        padding: 2px 6px; 
        border-radius: 4px; 
        border: 1px solid rgba(255, 176, 32, 0.4) !important; 
        font-weight: 700 !important; 
    }}

    div[data-testid="stForm"] {{
        background-color: rgba(15, 23, 42, 0.6) !important;
        border: 1px solid #334155 !important;
        border-radius: 8px !important;
        padding: 10px !important;
        margin-bottom: 12px !important;
    }}

    /* Lisibilité du parcours : panneau opaque, pas de cadres imbriqués, une seule logique de couleur */
    .st-key-parcours {{ background: rgba(15, 23, 42, 0.96) !important; }}
    div[class*="st-key-etape"] {{ border: none !important; box-shadow: none !important; background: transparent !important;
        border-bottom: 1px solid rgba(148, 163, 184, 0.15) !important; border-radius: 0 !important; }}
    div[class*="st-key-etape3"] {{ border-bottom: none !important; }}
    div[class*="_active"][class*="st-key-etape"] {{ background: rgba(255, 255, 255, 0.035) !important; border-radius: 12px !important;
        border-bottom-color: transparent !important; }}
    .hub-step-faite .hub-step-num {{ background: #10B981; color: #FFFFFF; }}
    .hub-step-active .hub-step-num {{ background: #F59E0B; color: #0F172A; box-shadow: 0 0 0 4px rgba(245, 158, 11, 0.25); }}
    .hub-step-verrou .hub-step-num {{ background: #475569; color: #E2E8F0; }}
    .hub-step-faite .hub-step-sub {{ color: #6EE7B7; }}
    .hub-note {{ color: #FDE68A; font-size: 13px; margin: 8px 2px 2px 2px; }}
    .hub-note strong {{ color: #FFFFFF; }}
    div[class*="st-key-etape2"] div[data-testid="stRadio"] {{ background: transparent !important; border: none !important;
        padding: 2px 0 !important; box-shadow: none !important; }}
    div[class*="st-key-etape2"] div[data-baseweb="select"] > div {{ border: 1px solid #CBD5E1 !important; }}
    div[class*="st-key-etape2"] div[data-baseweb="select"] > div:focus-within {{ border: 2px solid #F59E0B !important; }}
    .hub-field {{ color: #E2E8F0 !important; }}
    /* Case « tous les publics » de l'onglet Textes : même lisibilité que le choix du public. */
    .st-key-textes_tous_publics {{ background-color: rgba(15, 23, 42, 0.9) !important; border: 1px solid #334155 !important;
        border-radius: 8px !important; padding: 10px 14px !important; margin-top: 10px !important; }}
    .st-key-textes_tous_publics label, .st-key-textes_tous_publics label p,
    .st-key-textes_tous_publics label span, .st-key-textes_tous_publics label div {{ color: #FFFFFF !important;
        font-weight: 600 !important; font-size: 13.5px !important; }}
    .st-key-textes_tous_publics label > span:first-child {{ border: 2px solid #CBD5E1 !important; }}

    .img-zoomable {{
        transition: transform 0.3s cubic-bezier(0.25, 1, 0.5, 1), box-shadow 0.3s ease;
        cursor: zoom-in;
        border-radius: 6px;
    }}
    .img-zoomable:hover {{
        transform: scale(3);
        transform-origin: top right;
        z-index: 999999;
        position: relative;
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.7);
    }}
    .img-zoomable:active {{
        transform: scale(4.5);
        transform-origin: top right;
        cursor: zoom-out;
    }}
    </style> 
"""
st.markdown(css_pur, unsafe_allow_html=True)


# ======================================================================
# 4. CONFIGURATION DE L'IA & CHARGEMENT DES BASES
# ======================================================================
openai_api_key = st.secrets.get("OPENAI_API_KEY")
tavily_api_key = st.secrets.get("TAVILY_API_KEY")
# Aucun mot de passe de secours dans le code : sans secret configuré, l'accès admin reste fermé.
admin_secret_key = st.secrets.get("ADMIN_PASSWORD") or None
tavily_client = None
if tavily_api_key and TavilyClient:
    try:
        tavily_client = TavilyClient(api_key=tavily_api_key)
    except Exception:
        pass

# ✅ Modèle réglable sans toucher au code : secret Streamlit MODELE_IA (ex. "gpt-4.1" ou "gpt-4o").
# Sans ce secret, on garde gpt-4o-mini.
modele_ia = "gpt-4o-mini"  # Essai comparatif temporaire : mini seul, Albert suspendu.
from runtime_bootstrap import load_runtime
_generation_runtime = load_runtime()
TracedLLM = _generation_runtime.TracedLLM
usage_summary = _generation_runtime.usage_summary
review_exam_answer = _generation_runtime.review_exam_answer
import openai_direct
# Streamlit garde en mémoire l'ancien module après une mise à jour : le recharger s'il date d'avant les essais
# (29/12/2026, AttributeError ESSAIS en production).
if not hasattr(openai_direct, "ESSAIS"):
    import importlib
    openai_direct = importlib.reload(openai_direct)
# Depuis le 25/12/2026 (décision de Thierry) : gpt-6-luna sans réflexion partout, Terra en secours.
# gpt-4.1, gpt-4.1-mini et gpt-4o-mini sont arrêtés par OpenAI le 14 janvier 2027 (remplaçant désigné : gpt-6-luna).
# Objet partagé entre sessions : sans secours (le secours garde un état « en panne » pour la question en cours).
llm_defaut = openai_direct.modele(openai_api_key, max_tokens=900, timeout=45, secours=False) if openai_api_key else None
if openai_api_key:
    Settings.llm = OpenAI(
        model=modele_ia, temperature=0.0, api_key=openai_api_key, max_retries=0, timeout=45
    )
    Settings.embed_model = OpenAIEmbedding(
        model="text-embedding-3-small", api_key=openai_api_key
    )


def _donnees_nltk_disponibles():
    """Vrai si le découpage en phrases habituel (NLTK : punkt_tab et mots vides) peut se charger."""
    try:
        nltk.data.find("tokenizers/punkt_tab")
        nltk.data.find("corpora/stopwords")
        return True
    except LookupError:
        return False


def _decoupe_phrases_simple(texte):
    """Découpage en phrases sans NLTK : après . ! ? ou …, espaces conservés (le texte est restitué à l'identique)."""
    morceaux = re.findall(r"[^.!?…]+(?:[.!?…]+|$)\s*", texte or "")
    return [m for m in morceaux if m] or [texte or ""]


# 20/11/2026 : après un « Reboot app » (Python 3.14), les données NLTK ne se téléchargeaient plus et
# l'indexation plantait au démarrage (« Resource stopwords not found »). Sans ces données, le découpage
# des fiches en phrases passe par une règle simple ; quand elles sont présentes, rien ne change.
if not _donnees_nltk_disponibles():
    from llama_index.core.node_parser import SentenceSplitter
    Settings.node_parser = SentenceSplitter(chunking_tokenizer_fn=_decoupe_phrases_simple)
    print("NLTK indisponible : découpage des phrases par règle simple.")


def retirer_phrase_absence_apres_reponse(texte):
    """La consigne interdit la phrase d'absence après une réponse ; le modèle l'ajoutait encore (U-016)."""
    debut = texte.find("Je ne dispose pas de la procédure exacte")
    if debut <= 0 or not re.sub(r"<[^>]+>|\s", "", texte[:debut]):
        return texte  # phrase seule : c'est la vraie réponse d'absence
    fin = texte.find("DEC de votre académie.", debut)
    fin = fin + len("DEC de votre académie.") if fin != -1 else texte.find("\n", debut)
    reste = texte[fin:] if fin not in (-1, debut - 1) else ""
    avant = re.sub(r"<p>\s*$", "", texte[:debut])
    reste = re.sub(r"^\s*</p>", "", reste)
    return (avant + reste).rstrip()


RELANCE_FICHE_PRIORITAIRE = (
    "\n\nRELIS LES PASSAGES FOURNIS : une fiche prioritaire est une piste documentaire, pas une réponse imposée. "
    "Vérifie qu’elle traite le cas et que ses conditions, son diplôme, sa session et sa portée correspondent à la demande. "
    "Croise les passages complémentaires applicables. Si une partie est établie, réponds à cette partie puis précise "
    "le point non documenté. Si aucun passage ne répond, conserve cette limite sans substituer un cas voisin. "
    "N’invente pas une procédure pour supprimer une phrase d’absence."
)


# ✅ Liens officiels affichés sous les réponses de l'onglet Textes (aucun appel à l'IA, aucun token).
# Clé = nom du fichier dans data/ ; valeur = (libellé affiché, [(texte du lien, adresse), ...]).
# Pour ajouter un lien : ajouter une ligne ici. Sans entrée, le document s'affiche en texte simple.
SOURCES_REFERENCE = {
    "programmes_officiels_eps.txt": (
        "Programmes officiels d'EPS (collège et lycée)",
        [
            ("Programmes cycles 2, 3 et 4 (BO spécial n°11, 26 nov. 2015)", "https://www.education.gouv.fr/bo/15/Special11/MENE1526483A.htm"),
            ("Programme EPS lycée GT (BO spécial n°1, 22 janv. 2019)", "https://www.education.gouv.fr/bo/19/Special1/MENE1901574A.htm"),
        ],
    ),
    "complement_obligations_service_eps.txt": (
        "Obligations de service des professeurs d'EPS (décret 2014-940)",
        [("Circulaire d'application (BO)", "https://www.education.gouv.fr/bo/15/Hebdo14/MENH1506031C.htm")],
    ),
    "complement_natation_scolaire.txt": (
        "Natation scolaire et savoir-nager",
        [
            ("Circulaire 2017-127 (natation)", "https://ent2d.ac-bordeaux.fr/disciplines/eps/wp-content/uploads/sites/33/2018/09/Enseignement-de-la-natation-Circulaire-n%C2%B0-2017-127-du-22-8-2017.pdf"),
            ("Aisance aquatique (BO 2022)", "https://www.education.gouv.fr/bo/22/Hebdo9/MENE2129643N.htm"),
        ],
    ),
    "matrice_AFL_lycee.txt": (
        "Matrice des AFL du lycée (programmes 2019)",
        [("Programme EPS lycée GT (BO spécial n°1, 22 janv. 2019)", "https://www.education.gouv.fr/bo/19/Special1/MENE1901574A.htm")],
    ),
    "prog_apsa_lycee_tronc_commun.txt": (
        "Programmation des APSA au lycée (tronc commun)",
        [("Programme EPS lycée GT (BO spécial n°1, 22 janv. 2019)", "https://www.education.gouv.fr/bo/19/Special1/MENE1901574A.htm")],
    ),
    "programmes_college_2015_carte_mentale.txt": (
        "Programmes du collège 2015 (carte mentale)",
        [("Programmes cycles 2, 3 et 4 (BO spécial n°11, 26 nov. 2015)", "https://www.education.gouv.fr/bo/15/Special11/MENE1526483A.htm")],
    ),
}


def libelle_source(node_with_score, question=""):
    """Nom lisible (avec liens officiels si connus) du document d'où provient un extrait."""
    try:
        md = node_with_score.node.metadata or {}
    except Exception:
        return None
    titre = md.get("title")
    url = reference_url(md, question)
    if titre and url:
        return f'<a href="{url}" target="_blank" style="color: #FFB020 !important; text-decoration: underline;">{titre}</a>'
    if titre:
        return str(titre)
    src = md.get("source")
    if src:
        cle = str(src)
        m = re.search(r"\(([^()]+\.txt)\)\s*$", cle)
        if m:
            cle = m.group(1)
        if cle in SOURCES_REFERENCE:
            libelle, liens = SOURCES_REFERENCE[cle]
            html = libelle
            if liens:
                html += " — " + " · ".join(
                    f'<a href="{u}" target="_blank" style="color: #FFB020 !important; text-decoration: underline;">{t}</a>'
                    for t, u in liens
                )
            return html
        nom = re.sub(r"\.txt$", "", cle, flags=re.IGNORECASE).replace("_", " ").strip()
        return nom[:1].upper() + nom[1:]
    return None


def obtenir_cle_fichier():
    return fingerprint()


def charger_consignes_examens():
    documents_charges = []
    fp = "data/examens/memoire_examens_santorin.txt"
    if os.path.exists(fp):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                documents_charges.append(
                    Document(
                        text=f.read(),
                        metadata={"source": f"Mémoire Examens & Santorin ({fp})"},
                    )
                )
        except Exception:
            pass
    return documents_charges


def charger_consignes_ipack():
    documents_charges = []
    for fp in ["ipack.txt"]:
        if os.path.exists(fp):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    documents_charges.append(
                        Document(
                            text=f.read(),
                            metadata={"source": f"Règles iPackEPS ({fp})"},
                        )
                    )
            except Exception:
                pass
    return documents_charges


# ======================================================================
# DÉCOUPAGE DE LA MÉMOIRE PAR FICHE (iPackEPS et Examens)
# Avant : les fichiers étaient coupés en gros blocs de longueur fixe, chaque bloc mêlant plusieurs
# questions-réponses sans rapport. L'IA recevait 10 blocs fourre-tout et piochait la mauvaise fiche.
# Maintenant : une question-réponse (ou une situation) = un passage, précédé du titre de son article.
# Rien ne change dans la façon de remplir les fichiers .txt.
# ======================================================================
_RE_SEP = re.compile(r"^\s*[=\-]{10,}\s*$")
_RE_TITRE = re.compile(r"^(#{2,4}\s+\S|=== .+|TITRE\s*:\s*\S|\[(ARTICLE|SITUATION|SECTION|PROCÉDURE|PROCEDURE|DOC_REF|ERREUR|DIAGNOSTIC|OPTION)\b)")
_RE_QR = re.compile(r"^\s*-\s*Q\d+\b")
_RE_UNITE = re.compile(r"^([*\-•]\s+\S|\d+\.\s+\S|\s+[*\-]\s+\*\*Question\s*\d+)")


def decouper_en_fiches(texte, taille_bloc_entier=2200, taille_cible=1200):
    """
    Découpe une base documentaire en « fiches » cohérentes au lieu de blocs de longueur fixe :
    - un titre (###, [ARTICLE ...], [SITUATION ...], ligne soulignée) ouvre une nouvelle fiche ;
    - dans un article à questions/réponses (- Q1 / - R1), chaque question-réponse devient une fiche ;
    - un long passage sans questions/réponses est regroupé par puces, sans jamais couper une puce ;
    - chaque fiche commence par le titre de son article, pour rester compréhensible seule.
    """
    lignes = texte.replace("\r\n", "\n").split("\n")
    n = len(lignes)

    # 1) Repérage des titres
    est_titre = [False] * n
    for i, l in enumerate(lignes):
        if _RE_SEP.match(l):
            continue
        if _RE_TITRE.match(l):
            est_titre[i] = True
        elif l.strip() and i + 1 < n and _RE_SEP.match(lignes[i + 1]) and (i == 0 or _RE_SEP.match(lignes[i - 1]) or not lignes[i - 1].strip()):
            est_titre[i] = True

    # 2) Blocs = un titre + son contenu (les lignes de séparation sont ignorées)
    blocs, titre, corps = [], "", []
    for i, l in enumerate(lignes):
        if _RE_SEP.match(l):
            continue
        if est_titre[i]:
            if any(c.strip() for c in corps):
                blocs.append((titre, corps))
            elif titre:
                # titre sans contenu (ex. [SECTION ...]) : il sert de chapeau au titre suivant
                l = titre + " — " + l.lstrip("# ").strip()
            titre, corps = l.lstrip("# ").strip(), []
        else:
            corps.append(l)
    if any(c.strip() for c in corps):
        blocs.append((titre, corps))

    def _fiche(titre, lignes_corps):
        corps_txt = "\n".join(lignes_corps).strip()
        if not corps_txt:
            return None
        return (titre + "\n" + corps_txt).strip() if titre else corps_txt

    fiches = []
    for titre, corps in blocs:
        a_des_qr = any(_RE_QR.match(l) for l in corps)
        longueur = sum(len(l) + 1 for l in corps)

        if not a_des_qr and longueur <= taille_bloc_entier:
            f = _fiche(titre, corps)
            if f:
                fiches.append(f)
            continue

        # Découpage en unités
        unites, courante = [], []
        for l in corps:
            debut = _RE_QR.match(l) if a_des_qr else _RE_UNITE.match(l)
            if debut and any(c.strip() for c in courante):
                unites.append(courante)
                courante = []
            courante.append(l)
        if any(c.strip() for c in courante):
            unites.append(courante)

        if a_des_qr:
            # une question-réponse = une fiche ; le texte d'introduction de l'article = une fiche
            for u in unites:
                f = _fiche(titre, u)
                if f:
                    fiches.append(f)
        else:
            # Fiche « Question / Réponses par public » trop longue : la question est rappelée en tête de chaque morceau
            rappel = []
            if unites and "**Question**" in "\n".join(unites[0]) and len(unites) > 1:
                rappel, unites = unites[0], unites[1:]
            paquet, taille = list(rappel), 0
            for u in unites:
                t = sum(len(l) + 1 for l in u)
                if taille and taille + t > taille_cible:
                    f = _fiche(titre, paquet)
                    if f:
                        fiches.append(f)
                    paquet, taille = list(rappel), 0
                paquet.extend(u)
                taille += t
            f = _fiche(titre, paquet)
            if f:
                fiches.append(f)

    # 3) Suppression des doublons exacts
    vues, uniques = set(), []
    for f in fiches:
        cle = re.sub(r"\s+", " ", f)
        if cle not in vues:
            vues.add(cle)
            uniques.append(f)
    return uniques


def charger_dossier_txt_securise(chemin_dossier, par_fiche=False):
    docs_trouves = []
    for contenu, metadata in document_records(chemin_dossier):
        morceaux = decouper_en_fiches(contenu) or [contenu]
        for morceau in morceaux:
            if obsolete_reference(morceau):
                continue  # anciennes références : conservées mais non utilisées pour la session courante
            md_morceau = dict(metadata)
            fragment_title = next((line.lstrip('# ').strip() for line in morceau.splitlines() if line.strip()), '')
            md_morceau['title'] = fragment_title or metadata.get('title', '')
            md_morceau['examens'] = metadata.get('examens') or section_scopes(morceau.splitlines()[0])
            portee = ','.join(md_morceau['examens'])
            entete = ('[PORTEE: ' + portee + ']\n') if portee else ''
            provenance = '[DOCUMENT: ' + metadata['path'] + '; statut: ' + metadata['statut'] + ']\n'
            # Les métadonnées reprennent toute l'entrée du catalogue (motifs, réponses en dur…) : utiles au code,
            # elles ne doivent ni entrer dans les vecteurs ni compter dans la taille des morceaux, sinon une entrée
            # longue dépasse la taille de découpage (ValueError « Metadata length … is longer than chunk size »).
            cles_masquees = [k for k in md_morceau if k not in ('title', 'source', 'path', 'statut')]
            docs_trouves.append(Document(text=entete + provenance + morceau, metadata=md_morceau,
                                         excluded_embed_metadata_keys=cles_masquees,
                                         excluded_llm_metadata_keys=cles_masquees))
    return docs_trouves


@st.cache_resource(max_entries=1, show_spinner=False)
def initialiser_base_santorin(cle_fremt):
    docs_santorin = [
        Document(
            text=(
                "Fiche Mémo - Correction Partagée Santorin (DEC)."
                " Spécifications techniques sur la correction multiple."
            ),
            metadata={
                "title": "Correction Partagée",
                "url": (
                    "https://assistance.ac-noumea.nc/IMG/pdf/fm_correction_partagee.pdf"
                ),
            },
        )
    ]
    docs_santorin.extend(charger_dossier_txt_securise("data/examens", par_fiche=True))
    # memoire_examens_santorin.txt est déjà dans data/examens : on ne le recharge plus une 2e fois en un seul bloc
    # (il apparaissait en double dans les passages transmis à l'IA).
    return VectorStoreIndex.from_documents(docs_santorin).as_retriever(
        similarity_top_k=10
    )


@st.cache_resource(max_entries=1, show_spinner=False)
def initialiser_base_ipack(cle_fremt):
    docs_ipack = [
        Document(
            text=(
                "Guide Pratique iPackEPS - Saisie des structures"
                " trimestrielles, imports SIÈCLE / Pronote et gestion des"
                " statuts."
            ),
            metadata={
                "title": "Guide iPackEPS",
                "url": (
                    "https://eps.ac-normandie.fr/IMG/pdf/guide_utilisateur_professeur-2.pdf"
                ),
            },
        )
    ]
    docs_ipack.extend(charger_dossier_txt_securise("data/ipack", par_fiche=True))
    docs_ipack.extend(charger_consignes_ipack())
    return VectorStoreIndex.from_documents(docs_ipack).as_retriever(
        similarity_top_k=10
    )


@st.cache_resource(max_entries=1, show_spinner=False)
def initialiser_base_textes(cle_fremt):
    docs_textes = [
        Document(
            text=(
                "Base de données réglementaire globale pour les textes de lois"
                " du second degré et du premier degré."
            ),
            metadata={
                "title": "Légifrance",
                "url": "https://www.legifrance.gouv.fr/",
            },
        )
    ]
    docs_textes.extend(charger_dossier_txt_securise("data/textes"))
    # ✅ AJOUT : programmes officiels d'EPS (collège & lycées) rattachés à la partie Réglementation
    fp_prog = "data/programmes_officiels_eps.txt"
    if os.path.exists(fp_prog):
        try:
            with open(fp_prog, "r", encoding="utf-8", errors="ignore") as f:
                docs_textes.append(
                    Document(
                        text=f.read(),
                        metadata={"source": "programmes_officiels_eps.txt"},
                    )
                )
        except Exception:
            pass
    if os.path.exists("data/textes/premier_degré"):
        docs_textes.extend(charger_dossier_txt_securise("data/textes/premier_degré"))
    docs_textes.extend(charger_consignes_ipack())
    return VectorStoreIndex.from_documents(docs_textes, recursive=True).as_retriever(
        similarity_top_k=10
    )


@st.cache_resource(max_entries=1, show_spinner=False)
def initialiser_base_peda(cle_fremt):
    docs_peda = [
        Document(
            text=(
                "Base pédagogique officielle - Programmes collège, AFL lycée et ressources Edubase."
            ),
            metadata={
                "title": "Base Pédagogique EPS",
                "url": "https://eduscol.education.fr",
            },
        )
    ]
    docs_peda.extend(charger_dossier_txt_securise("data/peda"))
    return VectorStoreIndex.from_documents(docs_peda).as_retriever(
        similarity_top_k=10
    )


timestamp_fichier = obtenir_cle_fichier()
# ✅ AJOUT : recherche complémentaire PAR MOTS. La recherche « par le sens » ratait parfois la fiche qui contient
# pourtant les mots mêmes de la question (ex. « Santorin refuse ma note à virgule ») parce que d'autres fiches lui
# ressemblaient davantage. On repère donc aussi les fiches dont le titre, les mots-clés ou les questions types
# partagent des mots RARES avec la question, et on les transmet à l'IA en plus.
# Mots trop courants pour désigner le sujet d'une question (comparés sans accents, en minuscules).
# Ce nom manquait : la recherche par mots plantait en silence et ne renvoyait jamais aucune fiche.
_MOTS_NEUTRES_SUJET = {
    "les", "des", "une", "aux", "est", "sont", "que", "qui", "quoi", "dont", "pour", "par", "sur", "dans", "avec",
    "sans", "pas", "plus", "mais", "car", "comme", "tout", "tous", "toute", "toutes", "cette", "ces", "son", "ses",
    "leur", "leurs", "mon", "mes", "notre", "nos", "votre", "vos", "nous", "vous", "ils", "elle", "elles", "lui",
    "comment", "pourquoi", "quand", "quel", "quelle", "quels", "quelles", "faire", "fait", "faut", "peut", "peux",
    "dois", "doit", "avoir", "etre", "suis", "ete", "veux", "voudrais", "possible", "bonjour", "merci",
    "eleve", "eleves", "eps", "ipackeps", "ipack",
    # Mots de liaison qui faisaient remonter des fiches sans rapport (« alors que mon collègue l'a »).
    "alors", "aussi", "encore", "donc", "ainsi", "deja", "meme", "quoi", "cela",
}


def _racines_mots(txt):
    """Mots utiles d'un texte, réduits à leurs 6 premières lettres (verrouiller / verrouillage -> verrou)."""
    return {m[:6] for m in re.findall(r"[a-z0-9]{3,}", normaliser(txt)) if m not in _MOTS_NEUTRES_SUJET}


@st.cache_resource(max_entries=1, show_spinner=False)
def initialiser_recherche_mots(cle_fremt):
    import math
    bases = {}
    for nom, dossier in (("santorin", "data/examens"), ("ipack", "data/ipack")):
        fiches = []
        try:
            for d in charger_dossier_txt_securise(dossier, par_fiche=True):
                lignes = (d.text or "").split("\n")
                entete = lignes[:4] + [l for l in lignes[4:] if re.match(r"\s*-\s*(Mots-cl|Formulations|R[ée]ponse courte|Q\d* ?:)", l)][:8]
                racines = _racines_mots(" ".join(entete))
                # Le titre dit le sujet de la fiche : un mot de la question présent dans le titre départage
                # les fiches qui partagent autant de mots (bouton « Actualiser » absent -> droits du coordonnateur).
                titre = next((l for l in lignes if l.strip() and not re.match(r"\[(PORTEE|DOCUMENT):", l)), "")
                if racines:
                    fiches.append((d.text, racines, _racines_mots(titre)))
        except Exception as e_mots:
            print(f"Recherche par mots indisponible pour {nom} : {e_mots}")
            fiches = []
        frequence = {}
        for _, racines, _ in fiches:
            for r in racines:
                frequence[r] = frequence.get(r, 0) + 1
        n = max(len(fiches), 1)
        poids = {r: math.log(1 + n / c) for r, c in frequence.items()}
        bases[nom] = (fiches, poids)
    return bases


def chercher_par_mots(bases, nom, question, maximum=3):
    """Fiches de la base `nom` qui partagent le plus de mots rares avec la question (au moins deux)."""
    fiches, poids = bases.get(nom, ([], {}))
    q = _racines_mots(question)
    if re.search(r"\d,\d", question):
        q.add("virgul")  # une note écrite « 4,5 » : la fiche utile parle de « virgule »
    q = {r for r in q if r in poids}
    if len(q) < 2:
        return []
    total = sum(poids[r] for r in q)
    resultats = []
    for texte, racines, racines_titre in fiches:
        communs = q & racines
        if len(communs) >= 2:
            score = sum(poids[r] for r in communs)
            if score >= 0.35 * total:
                resultats.append((score + 0.5 * sum(poids[r] for r in communs & racines_titre), texte))
    resultats.sort(key=lambda x: -x[0])
    return [t for _, t in resultats[:maximum]]


retriever_santorin = initialiser_base_santorin(timestamp_fichier)
try:
    recherche_mots = initialiser_recherche_mots(timestamp_fichier)
except Exception:
    recherche_mots = {}
retriever_ipack = initialiser_base_ipack(timestamp_fichier)
retriever_textes = initialiser_base_textes(timestamp_fichier)
retriever_peda = initialiser_base_peda(timestamp_fichier)


# ======================================================================
# 🔔 VEILLE MENSUELLE (rapport déposé chaque mois dans docs/veille/ par une tâche programmée)
# ======================================================================
# L'ancienne veille Tavily affichait « nouveau » chaque mois sans comparer avec le mois précédent :
# remplacée par la lecture du dernier rapport, sans appel réseau ni IA.

# ======================================================================
# 🔑 ZONE SECRÈTE ADMIN (SIDEBAR DISCRÈTE POUR VOIR LES VEILLES)
# ======================================================================
from admin_style import ADMIN_CSS
st.markdown(ADMIN_CSS, unsafe_allow_html=True)
with st.container(border=True, key="hub_admin_login"):
    with st.expander("⚙️ Administration", expanded=False):
        mot_de_passe_entre = st.text_input("Mot de passe admin", type="password")
        if admin_secret_key and mot_de_passe_entre == admin_secret_key:
            st.session_state.is_admin = True
            st.success("Mode Admin activé (Veilles visibles)")
        elif mot_de_passe_entre:
            st.error("Mot de passe incorrect")

# Audit réservé aux administrateurs : aucune question enregistrée côté serveur.
if st.session_state.get("is_admin", False):
    from admin_csv_loader import load_csv_import
    render_admin_retest_113 = load_csv_import().render
    from admin_replay_loader import load_replay
    _admin_replay = load_replay()
    render_admin_retest_113_live = _admin_replay.render
    with st.container(border=True, key="hub_admin_tools"):
        render_admin_retest_113(st)
        render_admin_retest_113_live(st)

# ======================================================================
# 5. BANDEAU SUPÉRIEUR
# ======================================================================
st.markdown(
    f"""
    <div class="hub-header">
        <div style="display: flex; align-items: center; flex: 0 0 22%;">
            <img src="data:image/png;base64,{img_gauche}" height="60">
        </div>
        <div class="hub-title">
            <div class="title-row">
                <h1>HUB IA - EPS</h1>
                <span class="badge-visiteur">👁️ {nb_visites_reel}</span>
            </div>
            <p>ASSISTANCE iPackEPS · EXAMENS EPS · TEXTES OFFICIELS</p>
        </div>
        <div style="display: flex; justify-content: flex-end; align-items: center; flex: 0 0 22%; gap: 15px;">
            <img src="data:image/jpeg;base64,{img_droite}" class="img-zoomable" height="55">
        </div>
    </div>
""",
    unsafe_allow_html=True,
)

# Rappel d'échéance la veille et le jour même (config/echeances.json).
try:
    import echeances as _echeances
    for _rappel in _echeances.rappels(academie=st.session_state.get("academie_utilisateur")):
        st.warning("⏰ " + _rappel["libelle"])
    if st.session_state.get("is_admin", False):
        _a_revoir = _echeances.a_mettre_a_jour()
        _bientot = _echeances.prochaines()
        if _a_revoir or _bientot:
            with st.expander(f"📅 Échéances : {len(_a_revoir)} passée(s) à marquer dans les fiches, {len(_bientot)} dans les 14 jours"):
                for _e in _a_revoir:
                    st.markdown(f"- **Passée le {_echeances.date_fr(_e['_date'])}** : {_e['texte']} — fiche `{_e['fiche']}` à marquer « échéance passée », puis `fiche_revue: true` dans config/echeances.json.")
                for _e in _bientot:
                    st.markdown(f"- {_echeances.date_fr(_e['_date'])} : {_e['texte']}")
except Exception:
    pass

def _version_deployee():
    # Permet de savoir, pendant un retest, quel commit et quel modèle ont répondu.
    try:
        import subprocess
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=2, cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    except Exception:
        return ""
_sha = _version_deployee()

if st.session_state.get("is_admin", False):
    with st.container(border=True, key="hub_admin_model_tests"):
        st.caption("Accès GPT-5.4 : contrôle indépendant des essais ci-dessous, un appel très court facturable, sans Albert ni secours.")
        if st.button("Vérifier l’accès à GPT-5.4 avec la clé du Hub"):
            from model_access_probe import probe_gpt54
            with st.spinner("Vérification de l’accès GPT-5.4…"):
                st.session_state["gpt54_access_result"] = probe_gpt54(openai_api_key)
        _probe_result = st.session_state.get("gpt54_access_result")
        if _probe_result:
            if _probe_result["ok"]:
                st.success(_probe_result["message"])
                st.caption(f"Modèle confirmé : {_probe_result['model']} · entrée : {_probe_result['input_tokens']} jetons · sortie : {_probe_result['output_tokens']} jetons")
            else:
                st.warning(_probe_result["message"])
                if _probe_result.get("http_status"):
                    st.caption(f"HTTP {_probe_result['http_status']} · code : {_probe_result.get('error_code') or 'non précisé'}")
        st.checkbox("Mode documenté : réponse courte et extraits consultables", value=True, key="admin_faithful")
        # Albert retiré des essais le 25 octobre 2026 (non mis à disposition par l'institution) :
        # configuration unique « Mini seul » — gpt-4o-mini sélectionne puis rédige, sans pool ni Albert.
        st.session_state["admin_mini_albert"] = False
        st.session_state["admin_albert_only"] = False
        st.session_state["admin_mini_redige"] = True
        # Moteur des collègues depuis le 20 novembre 2026 : Mini seul (Albert retiré, rédaction devenue trop lente).
        # Décochée par défaut pour que l'admin voie la même chose que les collègues ; cocher = essai Albert.
        st.checkbox("Questions posées en direct : Albert rédige la réponse courte (Mini choisit les passages)", value=False,
                    key="admin_albert_redige",
                    help="Sans effet sur le rejeu CSV : le moteur du rejeu se choisit dans son propre bloc.")
        if st.session_state.get("admin_albert_redige"):
            st.caption("Essai Albert (différent des collègues) : gpt-4o-mini choisit les passages, Albert (gpt-oss-120b) rédige la réponse courte, "
                       "Mini rédige si Albert est indisponible. Le rejeu CSV garde son propre choix de moteur." + (" · version " + _sha if _sha else ""))
        else:
            st.caption("Comme les collègues : gpt-6-luna (sans réflexion) choisit les passages et rédige la réponse courte (gpt-6.1-terra en secours si Luna ne répond pas). Deux appels, extraits et contrôles conservés. Aucun appel à Albert."
                       + (" · version " + _sha if _sha else ""))

        from openai_test_adapter import TEST_MODELS
        _test_model_choice = st.selectbox("Modèle pour la sélection ET la rédaction", TEST_MODELS, index=3)
        _test_question_count = st.number_input("Nombre de questions de test", min_value=1, max_value=10, value=1, step=1)
        st.caption("Pour les essais GPT : deux appels API maximum par question, sélection 600 jetons de sortie et rédaction 1 600. Recherche documentaire hors compteurs.")
        if st.button("Activer le modèle choisi pour les prochaines questions"):
            st.session_state["openai_test_model"] = _test_model_choice
            st.session_state["gpt41_once_pending"] = int(_test_question_count)
        if st.button("Tester une fois mini avec la fiche diagnostique seule"):
            st.session_state.pop("short_prompt_pending", None)
            st.session_state["single_document_pending"] = True
            st.session_state.pop("gpt41_once_pending", None)
        if st.button("Tester une fois mini : fiche seule et consignes courtes"):
            st.session_state["single_document_pending"] = True
            st.session_state["short_prompt_pending"] = True
            st.session_state.pop("gpt41_once_pending", None)
        if st.session_state.get("short_prompt_pending"):
            st.info("ESSAI CONSIGNES COURTES armé : une question, même fiche seule, mini uniquement.")
        if st.session_state.get("single_document_pending"):
            st.info("ESSAI FICHE SEULE prêt : prochaine question directe dans Examens, mini aux deux étapes, une seule fiche au rédacteur. Aucun appel avant votre question.")
        if st.button("Arrêter les essais de modèle"):
            st.session_state.pop("single_document_pending", None)
            st.session_state.pop("short_prompt_pending", None)
            st.session_state.pop("gpt41_once_pending", None)
        if st.session_state.get("gpt41_once_pending") and st.session_state.get("admin_faithful", True):
            # Le mode documenté prime : l'essai de modèle serait consommé sans être appliqué.
            st.warning(f"Essai {st.session_state.get('openai_test_model', 'gpt-4.1')} armé mais sans effet tant que « Mode documenté » est coché "
                       "(les questions seraient décomptées sans utiliser ce modèle). Cliquez sur « Arrêter les essais de modèle » "
                       "ou décochez « Mode documenté » pour cet essai.")
        elif st.session_state.get("gpt41_once_pending"):
            st.info(f"ESSAI ACTIF : {st.session_state.get('openai_test_model', 'gpt-4.1')} pour la sélection ET la rédaction · {st.session_state['gpt41_once_pending']} question(s) restante(s) · sans Albert. Posez ensuite la question en direct, hors comparateur.")


if st.session_state.get("is_admin", False):
    import html as _html_veille
    from veille_mensuelle import dernier_rapport, texte_bandeau
    _rapport_veille = dernier_rapport()
    _titre_veille, _phrase_veille = texte_bandeau(_rapport_veille)
    _liste_veille = ""
    if _rapport_veille and _rapport_veille["titres"]:
        _liste_veille = "<ul style='margin: 6px 0 0 18px; padding: 0;'>" + "".join(
            f'<li><a href="{_html_veille.escape(u)}" target="_blank" style="color: #17365D !important;">{_html_veille.escape(t)}</a></li>'
            for t, u in _rapport_veille["titres"]) + "</ul>"
    _lien_veille = (f'<br><a href="{_rapport_veille["url"]}" target="_blank" style="color: #17365D !important; font-weight: bold; text-decoration: underline; display: inline-block; margin-top: 6px;">Lire le rapport complet</a>'
                    if _rapport_veille else "")
    _lien_veille += (
        '<br><a href="https://github.com/ThierryArmant/ipack-eps-aix-marseille2.0/tree/veille/controle-hebdomadaire/docs/veille" '
        'target="_blank" rel="noopener noreferrer" style="color: #17365D !important;">Rapports hebdomadaires</a>'
    )
    st.markdown(
        f"""
        <div style="background-color: #FFFFFF !important; backdrop-filter: blur(12px); border-left: 6px solid #FFB020; padding: 14px 18px; border-radius: 8px; margin-bottom: 15px; box-shadow: 0px 4px 10px rgba(0,0,0,0.3);">
            <div style="display: flex; align-items: flex-start; gap: 12px;">
                <span style="font-size: 22px; margin-top: 2px;">🔔</span>
                <div style="width: 100%;">
                    <strong style="color: #17365D !important; font-size: 14px; text-transform: uppercase;">{_html_veille.escape(_titre_veille)} (admin)</strong>
                    <div style="color: #14263D !important; font-size: 13.5px; margin-top: 6px;">{_html_veille.escape(_phrase_veille)}{_liste_veille}{_lien_veille}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# ======================================================================
# 6. ÉTAPE 1 : CHOIX DU CONTEXTE (3 ONGLETS)
# ======================================================================
label_titres = {
    "ipack": "🛠️ Mode Actif : Assistance Technique iPackEPS",
    "examens": (
        "📊 Mode Actif : Examens"
    ),
    "textes": (
        "🔒 Mode Actif : SÉCURITÉ & Responsabilité Juridique (Textes Officiels &"
        " Risques APPN)"
    ),
}

# « Tous publics » n'est plus un public de l'étape 1 : c'est une case de l'onglet Textes.
# Ancienne session ou ligne de rejeu « Tous publics » : public neutre + case cochée, onglet Textes.
if st.session_state.get("niveau_actif_form") == "Tous publics":
    st.session_state["niveau_actif_form"] = "Lycée Général & Techno"
    st.session_state["textes_tous_publics"] = True
    select_module(st.session_state, "textes")

# Le premier degré ouvre exclusivement les textes, même dans une session existante.
if st.session_state.get("niveau_actif_form") in ("1er degré", "Tous publics") and st.session_state.get("active_module") != "textes":
    select_module(st.session_state, "textes")

# On lit l'état actuel de la session (sécurisé)
module_actif = st.session_state.get("active_module")

titre_affiche = label_titres.get(
    module_actif,
    "⚠️ EN ATTENTE DE SÉLECTION DU CONTEXTE CI-DESSOUS ⬇️"
)
def _url_source(path, texte, question):
    """Lien du texte cité : URL du catalogue pour ce fichier, sinon première adresse web du passage."""
    import knowledge_catalog as _kc
    chemin = str(path or '')
    chemin = chemin[chemin.find('data/'):] if 'data/' in chemin else chemin
    md = _kc.catalog().get(chemin) or {}
    url = reference_url(md, question) if md else ''
    if not url:
        trouve = re.search(r'https?://[^\s)\]>»"]+', texte or '')
        url = trouve.group(0).rstrip('.,;') if trouve else ''
    return url


if st.session_state.get("is_admin", False):
    from admin_comparison_loader import load_comparison
    render_architecture_comparison = load_comparison().render
    from document_retrieval import retrieve_documents
    def _comparison_retrieve(question, public, mode, search_prompt=None):
        return retrieve_documents(
            prompt=question, p_norm=normaliser(question), p_low=question.lower(),
            niveau_actuel_form=public, mode=mode, est_college=public == "Collège (DNB)",
            est_clairement_lycee=contient_mot_cle(question.lower(), ["santorin", "ccf", "terminale", "cyclades", "epxcs", "bac", "cap", "lycée", "lycee", "lgt", "lp"]),
            mots_cles_intention_peda=[], recherche_mots=recherche_mots,
            chercher_par_mots=chercher_par_mots, retriever_textes=retriever_textes,
            retriever_peda=retriever_peda, retriever_santorin=retriever_santorin,
            retriever_ipack=retriever_ipack, libelle_source=libelle_source,
            _url_source=_url_source, search_prompt=search_prompt)
    _comparison_batch = st.session_state.get("audit113_batch") or {}
    if (_comparison_batch.get("comparison") == "mini_albert" and not _comparison_batch.get("stopped")
            and _comparison_batch.get("index", 0) < len(_comparison_batch.get("rows", []))):
        def _run_replay_model_comparison(row, academy):
            # Réglages propres au lot, sans modifier les modèles du hub ni autoriser un secours.
            mini = openai_direct.OpenAIDirect(openai_direct.MODELE_PRINCIPAL, openai_api_key,
                                              max_tokens=900, timeout=30)
            albert = _generation_runtime.albert_adapter.AlbertLLM(
                st.secrets.get("ALBERT_API_KEY"), _comparison_batch["albert_model"],
                temperature=0.0, timeout=30, allow_paused_test=True)
            return load_comparison().run_model_comparison(
                mini=mini, albert=albert, retrieve=_comparison_retrieve,
                question=row["question"], public=row["public"], mode=row["mode"],
                academy=academy, version=_sha)
        with st.spinner("Rejeu comparatif Mini / Albert : question " + str(_comparison_batch["index"] + 1)):
            _admin_replay.comparison_step(st.session_state, _run_replay_model_comparison, _sha)
        st.rerun()
    with st.container(border=True, key="hub_admin_comparison"):
        render_architecture_comparison(st, llm=llm_defaut, retrieve=_comparison_retrieve,
                                      version=_sha, model=openai_direct.MODELE_PRINCIPAL,
                                      albert_api_key=st.secrets.get("ALBERT_API_KEY"),
                                      albert_model=st.secrets.get("ALBERT_MODEL", ""))

def _bandeau_etape(numero, titre, sous_titre, couleur=""):
    """En-tête d'étape : pastille (✓ si faite, numéro sinon) et titre, dans le panneau du parcours.
    Une seule logique de couleur : vert = fait, ambre = en cours, gris = pas encore ouvert."""
    n = int(numero)
    etat = "faite" if n < _etape_active else ("active" if n == _etape_active else "verrou")
    pastille = "✓" if etat == "faite" else numero
    st.markdown(
        f'<div class="hub-step hub-step-{etat}"><span class="hub-step-num">{pastille}</span>'
        f'<div><div class="hub-step-title">{titre}</div><div class="hub-step-sub">{sous_titre}</div></div></div>',
        unsafe_allow_html=True,
    )


# Contrôle de la saisie publique avant le traitement RAG et le journal.
_SEGMENT_NOM = r"(?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿœ]*(?:[-’'][A-ZÀ-ÖØ-Þa-zà-öø-ÿœ]+)*|[A-ZÀ-ÖØ-Þ]{2,})"
_NOM_APRES_TITRE = re.compile(
    rf"\b(?i:Mme|Mademoiselle|Madame|Monsieur|M\.)(?:\s+){_SEGMENT_NOM}\b"
)
_NOM_COMPLET = re.compile(
    rf"\b{_SEGMENT_NOM}\s+{_SEGMENT_NOM}\b"
)
_COORDONNEE = re.compile(
    r"\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b"
    r"|(?<!\w)(?:(?:\+33|0033)[ .-]?[1-9]|0[1-9])(?:[ .-]?\d{2}){4}(?!\w)"
)
_TERMES_EPS = {
    "EPS", "CCF", "DNB", "CAP", "BAC", "GT", "PRO", "AFL", "APSA", "AS", "UNSS",
    "PPMS", "PAI", "PAP", "PPS", "SAE", "APPN", "LP", "BO", "STS", "ENT", "UAI",
    "PRONOTE", "SANTORIN", "CYCLADES", "IPACKEPS", "PARCOURSUP",
}


def _alerte_donnees_question(question):
    if _COORDONNEE.search(question):
        return (
            "Attention, votre question semble contenir une adresse électronique ou un numéro de téléphone. "
            "Retirez cette information, puis validez à nouveau."
        )
    nom_probable = any(
        not any(mot.upper() in _TERMES_EPS for mot in paire.split())
        and any(not mot.isupper() for mot in paire.split())
        for paire in _NOM_COMPLET.findall(question)
    )
    if _NOM_APRES_TITRE.search(question) or nom_probable:
        return (
            "Attention, votre question semble contenir un nom de personne. "
            "Remplacez-le par « un élève », « une collègue » ou « un parent » et retirez tout détail "
            "permettant d’identifier cette personne, puis validez à nouveau."
        )
    return ""


def _valider_question_hub():
    question = st.session_state.saisie_question_hub.strip()
    st.session_state.alerte_question_hub = _alerte_donnees_question(question)
    if question and not st.session_state.alerte_question_hub:
        st.session_state.current_prompt = question
        st.session_state.saisie_question_hub = ""


def _consigne(texte, couleur="amber"):
    """Indication courte dans le panneau : texte seul, sans cadre supplémentaire."""
    st.markdown(f'<div class="hub-note">{texte}</div>', unsafe_allow_html=True)


prompt = None
_contexte_ok = bool(st.session_state.get("contexte_valide"))
_academie_requise = module_actif in ("ipack", "examens")
_replay_question = bool(st.session_state.get("is_admin", False) and _admin_replay.is_replay_question(st.session_state))
if _academie_requise and not _replay_question and not st.session_state.get("academie_utilisateur") and st.session_state.get("academie_memorisee"):
    st.session_state.academie_utilisateur = st.session_state.academie_memorisee
if st.session_state.get("academie_utilisateur") and not _replay_question:
    st.session_state.academie_memorisee = st.session_state.academie_utilisateur
_academie_ok = not _academie_requise or bool(st.session_state.get("academie_utilisateur"))
if st.session_state.get("niveau_actif_form"):
    st.session_state.public_valide = True
_public_ok = bool(st.session_state.get("public_valide"))
_etape_active = 3 if ready_for_question(st.session_state) else (1 if not _public_ok else 2)


def _cle_etape(numero):
    # Une identité stable évite de recréer les widgets quand l'étape change d'état.
    return f"etape{numero}"


# PARCOURS EN TROIS ÉTAPES, RÉUNIES DANS UN SEUL PANNEAU
with st.container(key="parcours"):

    # ÉTAPE 1 : PUBLIC
    with st.container(key=_cle_etape(1)):
        _bandeau_etape("1", "Choisissez votre public", "Les contextes proposés s’adaptent au public choisi", "amber")

        def valider_public():
            select_public(st.session_state, st.session_state.get("niveau_actif_form"))

        st.markdown('<div class="hub-field">🎯 Public</div>', unsafe_allow_html=True)
        niveau_scolaire = st.radio(
            "Public cible",
            ["1er degré", "Collège", "Lycée Général & Techno", "Lycée Pro / CAP"],
            index=None, horizontal=True, key="niveau_actif_form", format_func=public_label,
            label_visibility="collapsed", on_change=valider_public,
        )

    # ÉTAPE 2 : CONTEXTE ET ACADÉMIE SI NÉCESSAIRE
    with st.container(key=_cle_etape(2)):
        _bandeau_etape("2", "Choisissez le contexte de votre question",
                       titre_affiche if _public_ok else "S’ouvre quand le public est choisi", "cyan")
        if _public_ok:
            modules_proposes = allowed_modules(st.session_state.get("niveau_actif_form"))
            if modules_proposes == ("textes",):
                st.button("📚 Textes & cadre réglementaire", use_container_width=True,
                          key="btn_se", type="primary")
            else:
                col_b1, col_b2, col_b3 = st.columns(3, gap="small")
                with col_b1:
                    if st.button("🛠️ iPackEPS", use_container_width=True, key="btn_ip",
                                 type="primary" if module_actif == "ipack" else "secondary"):
                        select_module(st.session_state, "ipack")
                        st.rerun()
                with col_b2:
                    if st.button("📊 Examens", use_container_width=True, key="btn_ex",
                                 type="primary" if module_actif == "examens" else "secondary"):
                        select_module(st.session_state, "examens")
                        st.rerun()
                with col_b3:
                    if st.button("🔒 Sécurité &\nCadres Règl.", use_container_width=True, key="btn_se",
                                 type="primary" if module_actif == "textes" else "secondary"):
                        select_module(st.session_state, "textes")
                        st.rerun()

            if st.session_state.get("active_module") == "textes":
                st.checkbox("Ma question vaut pour tous les publics (textes réglementaires généraux)",
                            key="textes_tous_publics")

            if _academie_requise and _replay_question:
                st.caption("Académie du rejeu : " + _admin_replay.academy_for_replay(st.session_state, "Non précisée"))
            elif _academie_requise:
                if not st.session_state.get("academie_utilisateur") and st.session_state.get("academie_memorisee"):
                    st.session_state.academie_utilisateur = st.session_state.academie_memorisee

                def memoriser_academie():
                    st.session_state.academie_memorisee = st.session_state.get("academie_utilisateur")

                st.markdown('<div class="hub-field">🏫 Académie <span style="font-weight: 400; text-transform: none;">— Choisissez votre académie</span></div>', unsafe_allow_html=True)
                st.selectbox("Votre académie", ACADEMIES, index=None,
                             placeholder="Choisissez votre académie", key="academie_utilisateur",
                             label_visibility="collapsed", on_change=memoriser_academie)
            else:
                st.caption("Si votre question concerne une consigne locale, indiquez l’académie dans votre question.")

    # ÉTAPE 3 : ZONE DE SAISIE DE LA QUESTION
    with st.container(key=_cle_etape(3)):
        _bandeau_etape("3", "Posez votre question",
                       "Une phrase complète : ce que vous faites, où ça bloque, le message affiché"
                       if _etape_active == 3 else ("S’ouvre quand l’académie et le public sont choisis" if _academie_requise else "S’ouvre quand le public est choisi"), "green")
        if _etape_active != 3:
            st.markdown('<div class="hub-champ-verrou">🔒 Décrivez votre problème en une phrase complète…</div>',
                        unsafe_allow_html=True)
        else:
            with st.form(key="form_question_hub"):
                col_input, col_submit = st.columns([5, 1])
                with col_input:
                    st.text_input(
                        "Question :",
                        key="saisie_question_hub",
                        placeholder=(
                            "🔺 Décrivez votre problème en une phrase complète : ce que vous faites, où ça bloque, le message affiché..."
                        ),
                        label_visibility="collapsed",
                    )
                with col_submit:
                    st.form_submit_button(
                        "🚀 Envoyer", use_container_width=True, type="primary",
                        on_click=_valider_question_hub,
                    )
                # Rappel discret sous la barre (l'œil reste sur la question) ; libère la hauteur d'un cadre.
                st.markdown(
                    '<div style="font-size:0.78rem;color:#CBD5E1;text-align:left;margin-top:-0.4rem;">'
                    '<strong>Protection des données :</strong> ne saisissez aucun nom, prénom ni information permettant d’identifier une personne. '
                    'Vérifiez vos copier-coller avant l’envoi.</div>',
                    unsafe_allow_html=True,
                )

                if alerte_question := st.session_state.get("alerte_question_hub"):
                    st.warning(alerte_question)

            _guide_mode = st.session_state.get("active_module")
            _guide_level = st.session_state.get("niveau_actif_form", "")
            if _guide_mode == "ipack" or (_guide_mode == "examens" and _guide_level in ("Lycée Général & Techno", "Lycée Pro / CAP")):
                _guide_public = st.session_state.get("niveau_actif_form", "")
                _guide_toggle = "guide_direct_" + _guide_mode + "_" + _guide_public
                # Étape 4 : le guide pas à pas, sans appel IA (ne coûte rien) ; même style que l'étape en cours.
                st.markdown(
                    '<div class="hub-step hub-step-active"><span class="hub-step-num">4</span>'
                    '<div><div class="hub-step-title">Ou suivez le guide pas à pas</div>'
                    '<div class="hub-step-sub">Choisissez ce que vous voulez faire : les étapes et les vidéos s’affichent tout de suite</div></div></div>',
                    unsafe_allow_html=True)
                if st.button("🧭 Ouvrir le guide pas à pas", key="ouvrir_" + _guide_toggle, use_container_width=True):
                    st.session_state[_guide_toggle] = not st.session_state.get(_guide_toggle, False)
                if st.session_state.get(_guide_toggle, False):
                    from guided_navigation import render_guide
                    with st.container(key="guide_callout_direct"):
                        render_guide(st, "direct_" + _guide_mode + "_" + _guide_public, public_label(_guide_public),
                                     mode=_guide_mode,
                                     on_done=lambda k=_guide_toggle: st.session_state.__setitem__(k, False))



# ======================================================================
# 9. TRAITEMENT RAG & FLUX DE MESSAGES
# ======================================================================
prompt_a_traiter = st.session_state.get("current_prompt", None)

if prompt_a_traiter:
    prompt = prompt_a_traiter
    
    # 🛡️️ SÉCURITÉ ANTI-DOUBLON ABSOLUE
    if "current_prompt" in st.session_state:
        del st.session_state.current_prompt

    # Une nouvelle question utilise uniquement son contexte et son texte.
    st.session_state.messages_hub = []
    question_affichee = prompt

    st.session_state.messages_hub.append({
        "role": "user",
        "type": "text",
        "content": f"<span style='color: white;'>{question_affichee}</span>",
        "question_brute": prompt,
    })
    
    # --- SPINNER NATIF STREAMLIT (ZÉRO DOUBLE BARRE / ZÉRO GLITCH) ---
    with st.spinner("⏳ Recherche dans la base documentaire et analyse en cours..."):
        
        mode = st.session_state.active_module
        p_low = prompt.lower()
        # Version sans accents, utilisée par les détections robustes (singulier/pluriel, accents oubliés)
        p_norm = normaliser(prompt)
        
        niveau_actuel_form = st.session_state.get("niveau_actif_form", "Collège (DNB)")
        if mode == "textes" and st.session_state.get("textes_tous_publics"):
            niveau_actuel_form = "Tous publics"
        niveau_initial, mode_initial = niveau_actuel_form, mode
        niveau_actuel_form, mode = effective_context(prompt, niveau_actuel_form, mode)
        academie_reponse, avertissement_academie_question = request_academy(
            prompt, mode_initial, st.session_state.get("academie_utilisateur"))
        if st.session_state.get("is_admin", False):
            academie_reponse, avertissement_academie_question = _admin_replay.academy_context_for_replay(
                st.session_state, academie_reponse, avertissement_academie_question)
        origine_reponse = "ia"

        onglets_noms = {
            "ipack": "l'onglet Assistance Technique iPackEPS",
            "examens": "l'onglet Examens",
            "textes": "l'onglet Sécurité & Responsabilité Juridique (Textes Officiels)",
        }
        contexte_choisi_nom = onglets_noms.get(mode, "un onglet de l'application")
        # Chaque soumission est réexaminée : aucune ancienne réponse réaffichée.

        # Valeurs par défaut : ces variables sont utilisées dans la mise en forme finale,
        # y compris dans le cas "hors-sujet" où elles ne sont pas recalculées plus bas.
        est_college = False
        # ✅ CORRECTION : sans cette valeur par défaut, une question hors-sujet posée dans l'onglet Textes faisait planter le hub
        sources_consultees = []
        fiches_diag = []   # (titre de la fiche, score) : passages transmis à l'IA, affichés en mode admin uniquement
        erreur_rag = ""
        diagnostic_ia = None
        usage_ia = {}
        from one_question_model_test import consume_model_test
        _test_runtime = _generation_runtime.single_document_test
        consume_single_document_test = _test_runtime.consume_single_document_test
        consume_short_prompt_test = _test_runtime.consume_short_prompt_test
        _single_target = _test_runtime.TARGET
        _short_prompt_test = consume_short_prompt_test(st.session_state, mode)
        _single_document_test = consume_single_document_test(st.session_state, mode)
        _test_model = consume_model_test(st.session_state)
        if _single_document_test:
            _test_model = "gpt-4o-mini"
        _test_gpt41 = bool(_test_model)
        _test_selector = None
        # Depuis le 26 octobre 2026, TOUS les utilisateurs ont le mode documenté (réponse courte + extraits
        # fidèles), Mini cherche et Albert rédige (Mini rédige si Albert est indisponible). Les collègues avaient
        # encore l'ancien moteur « Conditions / Démarches ». L'admin peut décocher « Mode documenté » pour comparer.
        _is_admin = st.session_state.get("is_admin", False)
        _faithful_trial = (mode in ("examens", "ipack", "textes")
            and (not _is_admin or st.session_state.get("admin_faithful", True)))
        _mixed_trial = (_is_admin and _faithful_trial and st.session_state.get("admin_mini_albert", True))
        _albert_only_trial = (st.session_state.get("is_admin", False)
            and st.session_state.get("admin_albert_only", True)
            and not _mixed_trial
            and mode in ("examens", "ipack", "textes"))
        if _albert_only_trial:
            _test_model = None
            _test_gpt41 = False
            _single_document_test = False
            _short_prompt_test = False
        if _faithful_trial:
            _test_model = None
            _test_gpt41 = False
            _single_document_test = False
            _short_prompt_test = False
        _provider_reponse = "openai" # Essai comparatif autorisé : Albert temporairement suspendu.
        if st.session_state.get("is_admin", False):
            _provider_reponse = _admin_replay.provider_for_replay(st.session_state, _provider_reponse)
        _generation_llm = _generation_runtime.generation_llm(
            openai_llm=llm_defaut, api_key=st.secrets.get("ALBERT_API_KEY"),
            albert_model=st.secrets.get("ALBERT_MODEL", ""),
            provider=_provider_reponse)
        if _test_gpt41:
            from openai_test_adapter import test_clients
            _test_selector, _generation_llm = test_clients(_test_model, openai_api_key)
        if _albert_only_trial or _mixed_trial:
            _generation_llm = _generation_runtime.albert_adapter.AlbertLLM(
                st.secrets.get("ALBERT_API_KEY"), st.secrets.get("ALBERT_MODEL") or "gpt-oss-120b",
                temperature=0.0, allow_paused_test=True)
        # Pendant un rejeu, le moteur choisi dans le bloc du rejeu prime sur la case des questions directes.
        _lot_moteur = (st.session_state.get("audit113_batch") or {}).get("moteur") if (
            (st.session_state.get("audit113_batch") or {}).get("waiting")) else None
        if _lot_moteur:
            _albert_redige_voulu = _lot_moteur == "albert_redige"
        elif _is_admin:
            _albert_redige_voulu = bool(st.session_state.get("admin_albert_redige", False))
        else:
            # Collègues : Mini rédige (décision de Thierry, 20 novembre 2026 : Albert 20 à 40 s par réponse).
            _albert_redige_voulu = False
        _albert_redige_trial = bool(_faithful_trial and not _mixed_trial and _albert_redige_voulu
                                    and st.secrets.get("ALBERT_API_KEY"))
        # Depuis le 20/11/2026 (décision de Thierry après rejeu : 33/37 contre 21/37 pour Mini seul) :
        # gpt-4.1 choisit les passages, Mini rédige, pour les collègues et les questions directes de l'admin.
        # Un lot de rejeu « Mini seul » ou « Albert » garde son moteur ; l'essai Albert de l'admin aussi.
        _gpt41_selection = bool(_faithful_trial and not _mixed_trial and not _albert_redige_trial
                                and _lot_moteur in (None, "gpt41_cherche", "gpt41_tout", "sol", "luna_low"))
        if _albert_redige_trial:
            _albert_adapter = _generation_runtime.albert_adapter
            _albert_redacteur = _albert_adapter.AlbertLLM(
                st.secrets.get("ALBERT_API_KEY"), st.secrets.get("ALBERT_MODEL") or "gpt-oss-120b",
                temperature=0.0, allow_paused_test=True)
            # Albert indisponible (quota, panne) : Mini rédige à sa place, sauf dans un lot de mesure d'Albert.
            _generation_llm = (_albert_redacteur if _lot_moteur == "albert_redige"
                               else _albert_adapter.AlbertWithFallback(_albert_redacteur, llm_defaut))
        if _mixed_trial and st.session_state.get("admin_mini_redige", True):
            # Rédacteur annoncé dans la trace (modèle de l'appel short_answer) : jamais de bascule silencieuse.
            _generation_llm = openai_direct.modele(openai_api_key, max_tokens=900, timeout=30)
        if _gpt41_selection and _lot_moteur in (None, "gpt41_tout"):
            # Depuis le 20/11/2026 (décision de Thierry après rejeu : 35/37 contre 33/37 avec Mini rédacteur) :
            # gpt-4.1 rédige aussi pour les collègues ; Mini en secours si gpt-4.1 ne répond pas.
            # Le lot « gpt-4.1 cherche, Mini rédige » garde Mini comme rédacteur, pour comparer.
            # Depuis le 25/12/2026 : gpt-6-luna rédige (sans réflexion), gpt-6.1-terra en secours.
            _generation_llm = openai_direct.modele(openai_api_key, max_tokens=900, timeout=40)
        if _gpt41_selection and _lot_moteur in getattr(openai_direct, "ESSAIS", {}):
            # Essais admin (Sol le 25/12, Luna « low » le 29/12/2026) : sans secours, pour mesurer le moteur seul.
            _generation_llm = openai_direct.essai(_lot_moteur, openai_api_key)
        llm_reponse = TracedLLM(_generation_llm, usage_ia, capture_text=False) if mode in ("examens", "ipack", "textes") else _generation_llm
        reponse_en_dur_ecartee = ""
        est_dnb = False
        est_sss = False
        est_shn = False
        texte_brut = ""
        badge, color_card = "INFORMATION", "general-card"

        # ==================================================================
        # 1. DÉFINITION DES MOTS-CLÉS PÉDAGOGIQUES (DÉCLENCHEURS RAG)
        # ==================================================================
        mots_cles_intention_peda = [
            "cycle", "séance", "seance", "situation", "apprentissage", "échauffement", "echauffement",
            "barème", "bareme", "grille", "afl", "afc", "compétence", "competence",
            "socle", "programme", "programmes", "didactique", "pédagogie", "pedagogie",
            "comment enseigner", "comment évaluer", "comment evaluer", "comment noter sur le terrain",
            "quel exercice", "quels exercices", "critère", "critères", "repère", "repères"
        ]

        # ==================================================================
        # 2. DISJONCTEUR DE SÉCURITÉ : DÉTECTION DES SUJETS HORS-SUJET
        # ==================================================================
        # Le catalogue connaît aussi les sujets professionnels courts (rémunération,
        # carrière, etc.). Cette reconnaissance ouvre la recherche sans rédiger de réponse.
        sujet_documente_textes = mode == "textes" and has_text_reference(prompt, niveau_actuel_form)
        if mode in ["ipack", "examens"]:
            est_totalement_hors_sujet = False
        else:
            mots_cles_eps_admin = [
                "ipack", "iPackEPS", "santorin", "cyclades", "arena", "pronote", 
                "ecoledirecte", "lsu", "imag'in", "imagin", "esterel", "siècle", "siecle",
                "dnb", "brevet", "bac", "cap", "ccf", "cahpn", "cahn", 
                "protocole", "protocoles", "lot", "lots", "saisie", "saisir", 
                "verrouillage", "verrouiller", "déverrouillage", "deverrouiller", 
                "évaluation", "evaluation", "note", "notes", "dispense", "dispensé",
                "inaptitude", "inapte", "candidat", "candidats", "jury", "jurys",
                "collège", "college", "lycée", "lycee", "maternelle", 
                "élémentaire", "elementaire", "segpa", "ulis", "terminale", 
                "tps", "ps", "ms", "gs", "cp", "ce1", "ce2", "cm1", "cm2", 
                "sss", "section sportive", "prépa-métiers", "prepa-metiers",
                "eps", "sport", "sports", "apsa", "relais", "handball", 
                "activite", "activites", "sauts", "lancers", "courses", 
                "appn", "tasa", "sauvetage", 
                "sécurité", "securite", "matériel", "materiel", "epi", "fauchon", 
                "responsabilité", "responsabilite", "circulaire", "officiel", 
                "textes", "loi", "décret", "arrete", "arrêté", "recteur", "rectrice", 
                "ia-ipr", "ipr", "sanction", "exclusion", "accident", "unss", 
                "fonction publique", "protection fonctionnelle", "direction", "chef d'établissement",
                "psc1", "psc", "secourisme", "secours", "cdsg", "jdc", "cadets"
            ] + mots_cles_intention_peda + [
                # ✅ AJOUT : vocabulaire de la réglementation / sécurité EPS (évite de bloquer des questions légitimes)
                "élève", "élèves", "professeur", "professeurs", "enseignant", "enseignants", "stagiaire", "titulaire",
                "contractuel", "remplaçant", "remplacement", "absence", "congé", "inspection", "inspecteur", "carrière",
                "gymnase", "vestiaire", "vestiaires", "piscine", "natation", "nager", "baignade", "bassin", "plongée",
                "voile", "escalade", "ski", "vtt", "vélo", "randonnée", "montagne", "course d'orientation", "orientation",
                "canoë", "kayak", "équitation", "boxe", "judo", "combat", "tir à l'arc", "trampoline", "gymnastique",
                "acrosport", "danse", "athlétisme", "rugby", "football", "basket", "volley", "badminton", "tennis", "golf",
                "sortie", "sorties", "voyage", "séjour", "encadrement", "encadrer", "surveillance", "surveiller",
                "assurance", "assurer", "agrément", "autorisation", "parents", "famille", "intervenant", "intervenants",
                "bénévole", "vacataire", "blessure", "blessé", "blessée", "défibrillateur", "dae", "vol", "perte",
                "dégradation", "règlement", "réglementation", "réglementaire", "juridique", "tribunal", "faute", "pénal",
                "obligation", "obligations", "décharge", "association sportive", "établissement", "chef", "cpe",
                "inapte", "inaptitude", "dispense", "dispensé", "certificat", "médical", "handicap", "ulis", "inclusion",
                "harcèlement", "laïcité", "tenue", "religieux", "discipline", "exclu", "exclure", "évaluation", "notation",
                "programme", "programmes", "socle", "enseignement", "option", "spécialité", "installation", "équipement",
                "entretien", "vérification", "agrès", "savoir nager", "savoir rouler", "stage", "formation", "concours",
                "capeps", "agrégation", "médecin", "infirmier", "infirmière", "premiers secours", "protocole",
                # ✅ AJOUT : examens, aménagements et inclusion (« Le tiers-temps est-il accordé avec un PAP ? » était rejeté)
                "examen", "examens", "épreuve", "épreuves", "aménagement", "aménagements", "aménager", "tiers-temps",
                "tiers temps", "temps majoré", "pap", "pai", "pps", "mdph", "aesh", "dys", "incluscol", "amex",
                "rectorat", "dasen", "académie", "académique", "ministère", "diplôme", "fiche individuelle", "fiches individuelles",
                # ✅ AJOUT : vie de l'établissement et des classes
                "classe", "classes", "groupe", "groupes", "collègue", "collègues", "sixième", "cinquième", "quatrième",
                "troisième", "seconde", "première", "6e", "5e", "4e", "3e", "accompagnement personnalisé", "devoirs faits",
                "emploi du temps", "heures", "section", "programmation", "nageur", "nageurs",
                # ✅ AJOUT : matériel sportif (« un but mobile semble instable » était rejeté)
                "but", "buts", "cage", "panier", "paniers", "poteau", "tapis", "filet", "agrée", "contrôle technique",
                # ✅ AJOUT (06/11/2026) : protection des données (« Demande d'exercice des droits RGPD » était rejetée avant la recherche)
                "rgpd", "données personnelles", "donnees personnelles", "protection des données", "cnil", "dpd", "dpo",
                "délégué à la protection", "droit d'accès", "droit d'effacement", "rectification", "exercice des droits",
                # ✅ AJOUT (07/12/2026) : image et numérique en cours d'EPS (« vidéo différée sur la tablette pour valider des figures en gym » était rejetée)
                "vidéo", "video", "vidéos", "filmer", "filmé", "film", "tablette", "tablettes", "caméra", "camera", "photo", "photos",
                "droit à l'image", "image", "smartphone", "téléphone", "numérique", "application", "appli", "tableur", "excel",
                "fichier", "données", "donnees", "gym", "figure", "figures", "test", "tests", "qualités physiques",
            ]
            
            # ✅ CORRECTION : les mots courts (ps, ms, cp, cap, bac, loi, eps...) sont cherchés
            # en mots entiers, pour qu'ils ne matchent plus à l'intérieur d'autres mots ("temps", "capacité"...)
            # Comparaison sans accents : "eleve" ou "élève" donnent le même résultat
            est_totalement_hors_sujet = not (
                sujet_documente_textes
                or contient_mot_cle(p_norm, [normaliser(m) for m in mots_cles_eps_admin])
            )

        if est_totalement_hors_sujet:
            rappel_hs = (
                "<div style='margin-bottom: 14px; padding: 10px; background-color: rgba(250, 204, 21, 0.1); color: #FDE047; border-radius: 6px; font-size: 12.5px; border: 1px solid rgba(250, 204, 21, 0.3);'>"
                "⚠️ <strong>Rappel :</strong> Cette assistance numérique est fournie à titre indicatif. La réponse ci-dessous devra être vérifiée et croisée avec les textes officiels en vigueur ou validée par votre hiérarchie (Chef d'établissement / IA-IPR / DEC)."
                "</div>"
            )
            texte_brut = rappel_hs + """<h3>🛑 HORS PÉRIMÈTRE INSTITUTIONNEL</h3>
<ul>
  <li><strong>Champ de compétence :</strong> Votre question semble étrangère aux domaines traités par cet assistant (Éducation Physique et Sportive, gestion administrative iPackEPS, examens et concours, ou réglementation juridique et institutionnelle).</li>
  <li><strong>Restriction d'usage :</strong> En tant qu'assistant numérique spécialisé, je ne suis pas programmé pour traiter des requêtes extérieures à ces périmètres professionnels.</li>
  <li><strong>Recommandation :</strong> Pour toute autre thématique, veuillez utiliser un outil généraliste ou vous référer directement aux services compétents de votre hiérarchie.</li>
</ul>"""
            badge, color_card = "⚖️️ HORS-SUJET", "securite-card"
            origine_reponse = "hors"
        else:
            texte_brut = ""
            extraits_doc = ""
            sources_consultees = []
            badge, color_card = "INFORMATION", "general-card"

            verites_terrain_pierre = ""
            try:
                for fp in ["get_par_pierre.txt", "gere_par_pierre.txt"]:
                    if os.path.exists(fp):
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            verites_terrain_pierre += f"\n--- REGLES DE PIERRE ---\n" + f.read() + "\n"
            except Exception:
                pass

            # ✅ CORRECTION : mots courts (6e, 5e, cap, bac, lp, lgt...) cherchés en mots entiers
            est_college = contient_mot_cle(p_low, ["6e", "5e", "4e", "3e", "collège", "college", "dnb", "brevet", "lsu"])
            est_clairement_lycee = contient_mot_cle(p_low, ["santorin", "ccf", "terminale", "cyclades", "epxcs", "bac", "cap", "lycée", "lycee", "lgt", "lp"])
            
            est_premier_degre = contient_mot_cle(p_low, [
                "tps", "ps", "ms", "gs", "cp", "ce1", "ce2", "cm1", "cm2", 
                "maternelle", "élémentaire", "elementaire", "atsem", "directeur d'école", "ien"
            ])

            if est_college and not est_clairement_lycee:
                contexte_actif = "college"
            else:
                contexte_actif = mode

            # ==================================================================
            # 3. LISTE DES DISJONCTEURS PYTHON
            # ==================================================================
            # ✅ CORRECTION 1 : Le disjoncteur Pronote/Ecole Directe est élargi aux mots "extraire" et "groupes"
            est_import_pronote = (mode == "ipack" and any(w in p_low for w in ["pronote", "ecole directe", "ecoledirecte", "ecole direct"]) and any(w in p_low for w in ["import", "importer", "extraire", "extraction", "élève", "eleve", "classe", "classes", "groupe", "groupes"]))
            # ✅ CORRECTION : la règle se déclenchait dès que la question contenait le mot « note » (ex. « note minimum de 16/20 »),
            # y compris dans l'onglet Textes. Il faut maintenant une vraie intention de saisie, dans l'onglet iPackEPS.
            est_saisir_notes = (
                mode == "ipack" and not est_import_pronote
                and contient(p_norm, [r"\bsaisi", r"\brentrer\b", r"\bentrer\b", r"\bmettre\b", r"carnet", r"coefficient", r"ponderation", r"\bnoter\b"])
                and contient(p_norm, [r"\bnotes?\b"])
                and not any(w in p_low for w in ["santorin", "cyclades", "protocole", "sequence", "séquence", "référentiel", "referentiel", "bloqu", "unss", "podium", "championnat", "texte officiel"])
            )
            est_connexion = (any(w in p_low for w in ["connecter", "connexion", "accéder", "acceder"]) and any(w in p_low for w in ["cyclades", "santorin", "imag'in", "imagin", "arena", "plateforme"]))
            # ✅ CORRECTION : « je me connecte à Santorin mais je ne vois aucun lot » recevait la fiche « accès par ARENA ».
            # La personne est déjà connectée : son problème (lots, élèves, protocoles absents) part à la recherche documentaire.
            est_connexion = est_connexion and not contient(p_norm, [r"\blots?\b", r"ne vois", r"vois (aucun|pas|rien|plus)", r"\baucune?s?\b", r"n'?apparai", r"apparai(t|ssent) pas"])
            est_date = ((not est_college) and any(phrase in p_low for phrase in ["quel est le calendrier", "quelles sont les dates", "date butoir de", "date de fermeture", "calendrier officiel"]) and any(w in p_low for w in ["saisie", "note", "notes", "fermeture", "santorin", "cyclades", "lot", "lots", "examen", "examens", "bac", "cap", "brevet"]))
            est_dnb = (mode != "textes") and any(w in p_low for w in ["dnb", "brevet", "collège", "college"]) and not any(w in p_low for w in ["bac", "lycée", "lycee", "cap"])
            est_sujet_secours = "sujet" in p_low and any(w in p_low for w in ["secours", "papier", "imprimer"])
            # « quatre activités, choix en fin d'année » (U-275) recevait une réponse qui validait le choix tardif.
            est_cap_3epreuves = (mode == "examens" and re.search(r"\bcap\b", p_low) is not None
                                 and re.search(r"\b(?:3|4|trois|quatre) (?:épreuves|epreuves|notes|activités|activites|apsa)\b", p_low) is not None)
            est_tasa = mode == "textes" and "tasa" in p_low
            est_unss = any(w in p_low for w in ["unss", "championnat de france", "championnats de france", "jeune juge", "jeunes juges", "jeune arbitre", "jeunes arbitres", "podium unss"])
            est_deplacer_candidat = (mode != "textes" and any(w in p_low for w in ["déplacer", "deplacer", "déplacement", "deplacement"]) and any(w in p_low for w in ["candidat", "élève", "eleve"]) and "lot" in p_low)
            est_eleve_arrivant = (mode != "textes" and any(w in p_low for w in ["arrive", "arrivant", "arrivée", "en cours d'année", "cours d annee"]) and any(w in p_low for w in ["élève", "eleve", "ccf", "examen", "groupe"]))
            est_apsa_etablissement_vs_nationale = (any(w in p_low for w in ["apsa établissement", "apsa etablissement", "liste nationale"]) and any(w in p_low for w in ["valide", "invalide", "relais", "sauts", "lancers", "statistiques", "cyclades"]))
            est_verrouiller_lot = (mode == "examens" and any(w in p_low for w in ["comment verrouiller", "je veux verrouiller", "pour verrouiller", "verrouiller mon lot", "verrouiller mes lots"]) and not any(w in p_low for w in ["déverrouiller", "deverrouiller", "incohérences", "incoherence", "erreur", "impossible", "candidature"]))
            # ✅ CORRECTION : « ferme » se déclenchait sur « fermeture des serveurs » ; mots entiers désormais, et une demande
            # d'extraction / export des notes n'est pas une demande de déverrouillage.
            est_deverrouiller_lot = (
                mode == "examens"
                and (contient(p_norm, [r"deverrouill", r"cadenas", r"\bferme(e|s|es)?\b", r"modifier (une |la |ma |mes )?notes?", r"\bverrouille(e|s|es)?\b"]))
                and any(w in p_low for w in ["santorin", "lot", "copie"])
                and not contient(p_norm, [r"extrai", r"extraction", r"\bexport", r"telecharg", r"\bcsv\b", r"excel", r"tableur", r"recapitulatif"])
                and not est_verrouiller_lot
            )
            est_dispense_totale = (mode != "textes" and any(w in p_low for w in ["dispensé", "dispense", "inapte", "inaptitude"]) and any(w in p_low for w in ["total", "toute l'année", "toute l'annee", "pour l'année", "pour l'annee", "toutes les épreuves", "toutes les epreuves"]))
            est_exclusion = (mode != "textes" and any(w in p_low for w in ["exclusion", "conseil de discipline", "exclu", "sanction"]) and any(w in p_low for w in ["ccf", "épreuve", "epreuve", "note", "rattrapage"]))
            est_aucun_eleve = (mode == "ipack" and any(w in p_low for w in ["aucun élève", "aucun eleve", "pas d'élève", "pas d'eleve", "liste vide", "aucun candidat"]))
            est_referentiels_rentree = (mode == "ipack" and any(phrase in p_low for phrase in ["configurer les référentiels de rentrée", "déclarer les apsa de rentrée", "dépôt initial des référentiels", "campagne de rentrée"]))
            est_sss = any(w in p_low for w in ["sss", "section sportive", "reconduction", "fermeture sss"])
            est_eppcs = (mode == "ipack" and any(w in p_low for w in ["eppcs", "specialite eps", "spécialité eps"]) and any(w in p_low for w in ["depot", "déposer", "fiche", "fiches", "certificative", "certificatives", "premiere", "première"]))
            est_shn = any(w in p_low for w in ["shn", "sportif de haut niveau", "haut niveau", "ppf", "sportifs de haut niveau"])
            est_creation_groupe = (mode == "ipack" and any(w in p_low for w in ["groupe", "groupes"]) and any(w in p_low for w in ["mélanger", "melanger", "plusieurs classes", "pas à la classe", "correspondent pas", "inter-classe", "interclasse", "barrette", "décloison", "decloison"]) and not any(w in p_low for w in ["eppcs", "sss", "ulis", "section sportive", "association sportive"]))
            est_ressaisie_rentree = (mode == "ipack" and any(w in p_low for w in ["resaisir", "ressaisir", "tout refaire", "effacer", "année dernière", "annee derniere", "recommencer"]) and any(w in p_low for w in ["données", "donnees", "l'an dernier", "an dernier", "tout"]))
            # ✅ AJOUT : même question posée autrement (« la structure est-elle reconduite d'une année sur l'autre ? », « est-ce conservé ? »).
            # Les questions sur la reconduction d'une SSS ou d'un protocole ne sont pas concernées.
            est_ressaisie_rentree = est_ressaisie_rentree or (
                mode == "ipack"
                and contient(p_norm, [r"reconduit", r"d.une annee (sur|a) l.autre", r"chaque (nouvelle )?annee", r"annee suivante", r"\bconserv", r"\bgarde(e|es|s)?\b", r"\bresaisi", r"\bressaisi"])
                and contient(p_norm, [r"structure", r"donnee", r"\bsaisi", r"etablissement", r"\beple\b", r"configuration", r"parametrage", r"\btout\b"])
                and not contient(p_norm, [r"\bsss\b", r"section sportive", r"protocole", r"referentiel", r"\bnotes?\b", r"appn"])
            )
            # ✅ CORRECTION : une question longue ou qui décrit un problème (projet annuel, APSA, bug, message d'erreur)
            # n'est pas une demande générale « comment gérer une SSS » : elle part au RAG pour une réponse précise.
            est_gestion_sss_ou_sport = (mode == "ipack" and any(w in p_low for w in ["sport etude", "sport-etude", "section sportive", "sss"]) and any(w in p_low for w in ["gerer", "gérer", "configurer", "créer", "creer"]) and len(prompt) < 200 and not any(w in p_low for w in ["projet", "bilan", "apsa", "bug", "erreur", "message", "fonctionn", "me dit", "tourne en rond"]))
            est_dossier_peda = any(w in p_low for w in ["dossier peda", "dossier pédagogique", "ou est mon dossier", "où est mon dossier"])
            est_sss_bloque = (mode == "ipack" and any(w in p_low for w in ["sss", "section sportive"]) and any(w in p_low for w in ["droit", "créer", "creer", "autorise", "bloque", "pas"]) and not any(w in p_low for w in ["projet annuel", "projet", "bilan", "apsa"]))
            # ✅ AJOUT : « j'ai créé mes groupes de section mais le Projet Annuel SSS dit qu'il n'y a pas de groupe SSS / pas d'APSA ».
            # Réponse fixe tirée des articles 17 (R2, R9), 31 (R2) et 111 d'ipack.txt : le RAG oubliait la cause principale (type SSS non activé).
            est_sss_projet_sans_groupe = (mode == "ipack" and any(w in p_low for w in ["sss", "section sportive"]) and any(w in p_low for w in ["projet annuel", "projet sss", "projet de section", "bilan sss", "bilan annuel"]) and any(w in p_low for w in ["groupe", "apsa"]) and any(w in p_low for w in ["pas cr", "pas de groupe", "aucun groupe", "aucune apsa", "pas d'apsa", "n'apparaît", "n'apparait", "apparaît pas", "apparait pas", "me dit", "m'indique", "bug", "tourne en rond", "pas fonctionn", "inactif", "inactive", "grisé", "grise"]))
            # ✅ AJOUT : question technique (iPackEPS / Cyclades / Santorin) posée par erreur dans l'onglet Textes.
            # La base « Textes » ne contient pas ces procédures : l'IA répondait quand même, à côté. On renvoie vers le bon onglet.
            _logiciel_cite = any(w in p_low for w in ["ipack", "cyclades", "santorin"])
            _geste_logiciel = any(w in p_low for w in ["bouton", "menu", "grisé", "grise", "cliquer", "clique", "importer", "import ", "exporter", "export ", "générer", "generer", "fichier", "configurer", "paramétrer", "parametrer", "message d'erreur", "bug", "connexion", "connecter"])
            _protocole_technique = ("protocole" in p_low and any(w in p_low for w in ["test du protocole", "test de protocole", "invalide", "rejeté", "rejete", "bloqué", "bloque", "certifiable", "certificative", "déclaré", "declare"]))
            _signal_fort = any(w in p_low for w in ["dossier eps", "dossier certificatif", "mon lot", "mes lots", "cadenas", "emploi du temps ipack"])
            est_mauvais_onglet = (mode == "textes" and (_signal_fort or _protocole_technique or (_logiciel_cite and _geste_logiciel)))
            est_mauvais_onglet_examens = est_mauvais_onglet and any(w in p_low for w in ["santorin", "mon lot", "mes lots", "cadenas", "copie", "saisie des notes", "saisir les notes", "saisir mes notes"])
            est_dates_ccf = (mode in ["ipack", "examens"] and any(w in p_low for w in ["date", "dates", "période", "periode", "calendrier"]) and any(w in p_low for w in ["ccf", "séquence", "sequence", "évaluation", "evaluation", "trimestre"]))
            # ✅ CORRECTION : « où définir les périodes de mes séquences d'apprentissage ? » recevait cette réponse sur les dates
            # de CCF, avec le menu [Séquences] / [Protocoles]. Le manuel (article 16) indique [Dossiers] > [Dossier EPS] > [Périodes] :
            # la question part donc à la recherche documentaire. Idem pour une demande de date LIMITE (fixée par la DEC).
            if est_dates_ccf and (
                (contient(p_norm, [r"periodes?"]) and "apprentissage" in p_norm and not contient(p_norm, [r"\bccf\b"]))
                or contient(p_norm, [r"date limite", r"dates limites", r"jusqu.a quand", r"jusqu.a quelle date", r"avant quelle date", r"dernier delai"])
            ):
                est_dates_ccf = False
            est_equipe_eps = (mode == "ipack" and any(w in p_low for w in ["enseignant", "enseignants", "professeur", "professeurs", "prof", "profs", "équipe", "equipe", "collègue", "collegue"]) and any(w in p_low for w in ["ajouter", "ajout", "manque", "manquant", "pas sur", "absent", "actualiser"]))
            est_doc_synthese = (mode == "ipack" and any(w in p_low for w in ["97%", "97 %", "synthèse", "synthese", "voie générale", "voie generale", "voie pro"]) and any(w in p_low for w in ["attente", "bloqué", "bloque", "dépôt", "depot", "manque", "0 0 1"]))
            # ✅ AJOUT (historique des questions) : 5 questions sur ce document, 1 seule déclenchait la réponse.
            # « en quoi consiste », « où trouver le modèle », « qu'est-ce que le fichier synthèse »... et aussi dans l'onglet Examens.
            est_doc_synthese = est_doc_synthese or (
                mode in ("ipack", "examens")
                and contient(p_norm, [r"synthese"])
                and contient(p_norm, [r"\bdoc\b", r"document", r"fichier", r"dossier", r"modele"])
                and contient(p_norm, [r"voie (general|techno|pro)", r"etablissement", r"ipack", r"referen", r"depot", r"deposer", r"97"])
            )
            # ✅ CORRECTION : détection robuste des élèves inactifs / partis / inexistants.
            # - texte sans accents (p_norm), radicaux et mots entiers (singulier ET pluriel : "eleve" / "eleves")
            # - ajout de "inexistant", "fantôme", "radié", "n'est plus", "sortir", etc.
            # - exclusion des questions de groupe (déjà traitées ailleurs)
            est_eleves_inactifs = (
                mode == "ipack"
                and contient(p_norm, [r"\beleves?\b", r"\bcandidats?\b", r"\bfiches?\b"])
                and contient(p_norm, [
                    r"inexist", r"inactif", r"\bpartis?\b", r"quitt", r"radie",
                    r"fantome", r"en trop", r"n'?est plus", r"plus dans",
                    r"\bsortir\b", r"\bsortis?\b", r"retirer", r"enlever", r"supprim", r"disparai"
                ])
                and not contient(p_norm, [r"groupes?\b"])
            )
            # ✅ CORRECTION : seuls les mots vraiment pédagogiques bloquent le RAG
            # (avant : "cycle", "situation", "programme", "grille"... bloquaient des questions iPackEPS légitimes)
            mots_peda_stricts = [
                "séance", "seance", "échauffement", "echauffement", "didactique", "pédagogie", "pedagogie",
                "comment enseigner", "comment évaluer", "comment evaluer", "quel exercice", "quels exercices",
                "comment noter sur le terrain",
            ]
            est_question_pedagogique = (
                mode != "textes" 
                and any(w in p_low for w in mots_peda_stricts)
                and not any(w in p_low for w in ["groupe", "classe", "import", "pronote", "lot", "santorin", "cyclades", "paramètre", "configurer", "protocole", "dossier eps", "apsa", "sequence", "séquence", "référentiel", "referentiel", "certificati", "dossier"])
                # ✅ CORRECTION : « comment évaluer un sportif de haut niveau au bac ? » était renvoyé comme question pédagogique.
                # Une question d'examen (bac, CAP, CCF, épreuve, haut niveau, dispense) n'est pas de la pédagogie de terrain.
                and not est_shn
                and not contient(p_norm, [r"\bbac\b", r"baccalaur", r"\bcap\b", r"\bccf\b", r"\bexamens?\b", r"\bepreuves?\b", r"dispens", r"inapt"])
            )
            # ✅ AJOUT (10 novembre 2026, demande de T. Armant) : le hub ne produit ni fiche didactique ni contenu de séance,
            # dans aucun onglet (question réelle : « quel contenu en acrosport sur le site ? »). Les champs d'apprentissage,
            # AFL / AFLP, programmes et toutes les questions de sécurité, de responsabilité ou d'examen restent traités.
            demande_contenu_didactique_q = demande_contenu_didactique(p_norm)
            # Préparation des concours (Capeps, agrégation, CRPE) : réponse fixe, sans appel IA (18 novembre 2026).
            demande_concours_q = demande_preparation_concours(p_norm)
            est_question_pedagogique = est_question_pedagogique or demande_contenu_didactique_q

            # ✅ INTERRUPTEURS MIS EN VEILLE (revue du 6 octobre 2026, validée par T. Armant).
            # Ces réponses toutes faites étaient vagues ou donnaient un chemin de menu différent du tutoriel officiel,
            # alors que la base documentaire contient désormais la procédure exacte. Elles passaient DEVANT la base :
            # le collègue recevait la moins bonne des deux réponses. On laisse donc la base répondre.
            # Pour en réactiver un : retirer simplement sa ligne ci-dessous (le texte de la réponse est conservé plus bas).
            est_connexion = False            # les accès et missions varient selon le circuit ; consulter les fiches
            est_import_pronote = False        # « paramètres d'importation » -> la base donne [Dossier EPS] > [Élèves] > [Importer un fichier Pronote]
            est_deverrouiller_lot = False     # éviter une consigne universelle sans guide/version
            est_verrouiller_lot = False       # bouton « en bas » -> le tutoriel dit [Verrouiller] en haut à droite
            est_dates_ccf = False             # « [Séquences] ou [Protocoles] selon l'affichage » -> chemin exact dans la base
            est_creation_groupe = False       # « [Classes / Groupes] » -> [Dossier EPS] > [Groupes] puis [Élèves]
            est_gestion_sss_ou_sport = False  # « onglet [Mes Élèves] » -> [Dossier EPS] > [Élèves] ; dossier Sports-Études à part
            est_aucun_eleve = False           # actualisation dans [Élèves] -> en réalité [Classes] > importation des élèves
            est_eleves_inactifs = False       # même chemin que ci-dessus
            est_referentiels_rentree = False  # « cochez les champs d'apprentissage » -> procédure exacte dans la base
            est_equipe_eps = False            # ne parlait pas de l'intervenant extérieur (cas du vacataire)

            # Ces anciennes réponses sans preuve sélectionnée contournent les fiches.
            est_date = False
            est_tasa = False
            est_sujet_secours = False
            est_saisir_notes = False

            est_dispense_totale = False  # décision médicale : contexte du diplôme et textes actuels requis

            est_cas_direct = (
                (mode != "textes") 
                and (
                    est_connexion or est_date or est_sujet_secours or est_cap_3epreuves or est_deplacer_candidat
                    or est_eleve_arrivant or est_apsa_etablissement_vs_nationale or est_verrouiller_lot
                    or est_deverrouiller_lot or est_dispense_totale or est_saisir_notes or est_exclusion
                    or est_aucun_eleve or est_referentiels_rentree or est_import_pronote or est_sss_bloque or est_sss_projet_sans_groupe
                    or est_gestion_sss_ou_sport or est_dossier_peda or est_creation_groupe or est_ressaisie_rentree
                    or est_dates_ccf or est_equipe_eps or est_doc_synthese or est_eleves_inactifs
                    or est_question_pedagogique
                )
            ) or est_tasa or est_unss or est_mauvais_onglet or demande_contenu_didactique_q or demande_concours_q

            # ✅ AJOUT : question trop courte (3 mots ou moins) sans réponse directe connue.
            # Avant, ce filtre était confié à l'IA : un appel complet (consignes + 10 passages) pour répondre « reformulez ».
            # Il est maintenant fait ici, sans appel à l'IA, donc sans coût.
            est_question_trop_courte = (
                not est_cas_direct and not sujet_documente_textes and len(prompt.split()) <= 3
            )
            if est_question_trop_courte:
                est_cas_direct = True

            if est_question_trop_courte:
                origine_reponse = "courte"
            elif est_mauvais_onglet:
                origine_reponse = "onglet"
            elif est_cas_direct:
                origine_reponse = "direct"

            from question_preflight import prepare_question
            _orientation = prepare_question(prompt, niveau_actuel_form, mode)
            _guide_demande = _orientation['guide']
            demande_precision = _orientation['precision']
            reponse_documentee = _orientation['documented_answer']
            source_documentee = _orientation['documented_source']
            if demande_precision:
                est_cas_direct = True
                origine_reponse = 'clarification'
            if reponse_documentee:
                est_cas_direct = True
                origine_reponse = 'documentee'

            # ==================================================================
            # 4. APPEL AU RAG (BASE DOCUMENTAIRE) POUR L'IA
            # ==================================================================
            # La sélection des fiches ne dépend ni du rédacteur ni de la clé Albert.
            _orientation_active = (mode in ('ipack', 'examens')
                and (st.secrets.get('ORIENTATION_FICHES') or 'gpt_shortlist').strip().lower() == 'gpt_shortlist')

            if _test_gpt41 and mode in ('ipack', 'examens'):
                _orientation_active = True
            if _albert_only_trial:
                _orientation_active = False
            if _faithful_trial:
                _orientation_active = False

            def _recherche_documentaire(defer_exclusivity=False):
                from document_retrieval import retrieve_documents
                return retrieve_documents(
                    prompt=prompt,
                    p_norm=p_norm,
                    p_low=p_low,
                    niveau_actuel_form=niveau_actuel_form,
                    mode=mode,
                    est_college=est_college,
                    est_clairement_lycee=est_clairement_lycee,
                    mots_cles_intention_peda=mots_cles_intention_peda,
                    recherche_mots=recherche_mots,
                    chercher_par_mots=chercher_par_mots,
                    retriever_textes=retriever_textes,
                    retriever_peda=retriever_peda,
                    retriever_santorin=retriever_santorin,
                    retriever_ipack=retriever_ipack,
                    libelle_source=libelle_source,
                    _url_source=_url_source,
                    reference_notice=reference_notice,
                    defer_exclusivity=defer_exclusivity,
                )

            if openai_api_key and not est_cas_direct:
                extraits_doc, sources_consultees, fiches_diag, erreur_rag = _recherche_documentaire(defer_exclusivity=_orientation_active)

            besoin_ia = False  # passe à True si aucune réponse en dur ne convient : c'est alors l'IA qui répond

            # ==================================================================
            # 5. TEXTES BRUTS POUR LES DISJONCTEURS (CAS DIRECTS)
            # ==================================================================
            if reponse_documentee:
                texte_brut = '<p>' + html_lib.escape(reponse_documentee).replace('\n', '</p><p>') + '</p>'
                _avert_acad = avertissement_reponse_directe(academie_reponse)
                if _avert_acad and source_documentee.get('title') in titres_aix(catalog()):
                    texte_brut = '<p><strong>' + html_lib.escape(_avert_acad) + '</strong></p>' + texte_brut
                sources_consultees = [(source_documentee.get('title', '') + ' — ' + reference_url(source_documentee, prompt), None)]
                if True:
                    # Tous les onglets : le texte lu est donné juste après la réponse, sans clic.
                    _url_doc = str(reference_url(source_documentee, prompt) or '')
                    _lien_doc = (' — <a href="' + html_lib.escape(_url_doc, quote=True) + '" target="_blank" rel="noopener noreferrer">' + _generation_runtime.exact_source_answer.libelle_lien(_url_doc) + '</a>'
                                 if _url_doc.startswith(('https://', 'http://')) else '')
                    texte_brut += ('<p>📄 Texte en lien : '
                                   + html_lib.escape(source_documentee.get('title', '')) + _lien_doc + '</p>')
                badge, color_card = 'RÉPONSE DOCUMENTÉE', 'general-card'
            elif demande_precision:
                texte_brut = '<p>' + demande_precision + '</p>'
                badge, color_card = (('AIDE EXAMENS' if mode == "examens" else 'AIDE iPACKEPS') if _guide_demande else 'PRÉCISIONS NÉCESSAIRES'), 'general-card'
            elif est_question_trop_courte:
                texte_brut = """<h3>✍️ POUVEZ-VOUS PRÉCISER VOTRE QUESTION ?</h3>
<p>Votre demande est trop courte pour que je retrouve la bonne fiche. Pour une réponse précise du premier coup, décrivez en une ou deux phrases :</p>
<ul>
  <li><strong>ce que vous cherchez à faire</strong> (par exemple : créer un groupe, saisir des notes, exporter vers Cyclades) ;</li>
  <li><strong>ce que vous avez déjà fait</strong> et à quel endroit vous êtes bloqué ;</li>
  <li><strong>le message exact affiché</strong> à l'écran, s'il y en a un.</li>
</ul>
<p><strong>Exemple :</strong> « J'ai créé mes groupes de section sportive, mais le projet annuel SSS m'indique qu'il n'y a aucun groupe de type SSS. »</p>"""
                badge, color_card = "INFORMATION", "general-card"

            elif est_mauvais_onglet and not (est_tasa or est_unss):
                if est_mauvais_onglet_examens:
                    onglet_conseille = "Examens"
                    objet_onglet = "la saisie des notes, les lots et les copies dans Santorin"
                else:
                    onglet_conseille = "Assistance Technique iPackEPS"
                    objet_onglet = "la configuration d'iPackEPS (groupes, APSA, protocoles, export vers Cyclades)"
                texte_brut = f"""<h3>🔀 CETTE QUESTION RELÈVE D'UN AUTRE ONGLET</h3>
<p><strong>Pourquoi je ne réponds pas ici :</strong> vous êtes dans l'onglet « Sécurité & Responsabilité Juridique (Textes Officiels) », qui ne consulte que les textes réglementaires. Votre question porte sur {objet_onglet} : les procédures correspondantes ne sont pas dans cette base, et une réponse donnée ici risquerait d'être fausse.</p>
<p><strong>Que faire :</strong> revenez à l'étape 1, choisissez l'onglet <strong>« {onglet_conseille} »</strong>, gardez le même public, et reposez la même question.</p>"""
                badge, color_card = "⚖️ TEXTES OFFICIELS", "securite-card"

            elif est_import_pronote:
                texte_brut = """<h3>📥 IMPORTATION DES GROUPES ET ÉLÈVES DEPUIS PRONOTE / ECOLE DIRECTE</h3>
<p><strong>Principe :</strong> L'importation des données d'élèves depuis votre logiciel de vie scolaire permet d'initialiser vos classes rapidement dans iPackEPS.</p>
<p><strong>Procédure :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Rendez-vous dans les paramètres d'importation de votre établissement sur iPackEPS.</li>
  <li><strong>[Étape 2]</strong> Chargez le fichier d'export généré par votre logiciel de vie scolaire (Pronote, École Directe).</li>
  <li><strong>[Étape 3]</strong> Validez l'importation pour peupler vos listes d'élèves.</li>
</ol>
📺 Tutoriel associé : import_eleves_pronote.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_connexion:
                texte_brut = """<h3>🌐 ACCÈS AUX PLATEFORMES PROFESSIONNELLES (CYCLADES, SANTORIN, IMAG'IN)</h3>
<p><strong>Règle d'or absolue :</strong> Aucun enseignant ou personnel ne se connecte par un site web académique public (type site grand public de l'académie).</p>
<p><strong>Portail d'accès unique :</strong> L'accès à TOUTES les applications professionnelles et d'examen se fait IMPÉRATIVEMENT et exclusivement par le portail professionnel institutionnel <strong>ARENA</strong> (ou l'intranet académique) à l'aide de vos identifiants professionnels (e-mail académique + mot de passe).</p>"""
                badge, color_card = "🌐 ACCÈS INSTITUTIONNEL", ("santorin-card" if mode == "examens" else "general-card")

            elif est_saisir_notes:
                texte_brut = """<h3>⚠️ RÈGLE FONDAMENTALE : iPACKEPS N'EST PAS UN CARNET DE NOTES</h3>
<p><strong>Règle absolue :</strong> iPackEPS n'est en aucun cas un carnet de notes ou un logiciel de notation. Il est <strong>strictement impossible</strong> d'y saisir des notes.</p>
<p><strong>Outil dédié :</strong> Utilisez exclusivement Pronote, ÉcoleDirecte ou le LSU selon votre niveau.</p>"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_date:
                texte_brut = """<h3>📅 CALENDRIER OFFICIEL DES EXAMENS & SAISIE DES NOTES</h3>
<p><strong>Principe réglementaire :</strong> Les dates butoirs de saisie des notes et de clôture des serveurs (Santorin / Cyclades) sont fixées annuellement par le calendrier officiel publié au Bulletin Officiel (BO) et précisées par la circulaire DEC de votre académie.</p>"""
                badge, color_card = "📅 CALENDRIER OFFICIEL", ("santorin-card" if mode == "examens" else "general-card")

            elif est_tasa:
                # ✅ CORRECTION : le "<" est remplacé par "&lt;" pour ne pas être interprété comme une balise HTML
                texte_brut = """<h3>🏊 CADRE RÉGLEMENTAIRE - TEST D'APTITUDE AU SAUVETAGE AQUATIQUE (TASA)</h3>
<p><strong>Obligation de qualification :</strong> Obligatoire pour tout enseignant d'EPS dès sa nomination.</p>
<p><strong>Protocole technique :</strong> 100m en continu &lt; 3 min 45 s avec parcours spécifique et recherche de mannequin.</p>"""
                badge, color_card = "⚖️ TEXTES OFFICIELS", "securite-card"

            elif est_sujet_secours:
                texte_brut = """<h3>⚠️ PAS DE SUJET DE SECOURS EN EPS</h3>
<p><strong>NON :</strong> il n'existe pas de sujet de secours en EPS. Cela figurait dans d'anciens textes, ce n'est plus le cas. Il n'y a pas non plus de sujet écrit ou papier : l'évaluation est pratique.</p>"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_cap_3epreuves:
                # Le BA spécial n° 549 d'Aix-Marseille (session 2026) permet d'organiser 3 épreuves si l'élève
                # en retient 2 en début d'année : l'ancienne réponse « pas 3 » contredisait ce texte.
                texte_brut = """<h3>CAP : 2 ÉPREUVES CERTIFIENT, CHOISIES EN DÉBUT D'ANNÉE</h3>
<p>En CAP, la note d'EPS repose sur <strong>2 épreuves</strong> relevant de <strong>2 champs d'apprentissage différents</strong> (circulaire CAP du 27 août 2025, <strong>MENE2517122C</strong>).</p>
<p>Si l'établissement organise <strong>3 épreuves</strong>, l'élève <strong>retient 2 épreuves en début d'année</strong> (bulletin académique spécial n° 549 d'Aix-Marseille, session 2026). Faire passer les 3 épreuves pour garder ensuite les 2 meilleures notes n'est pas prévu.</p>
<p><strong>Plus de 3 activités, ou un choix en fin d'année :</strong> aucun texte relu ne prévoit un choix de 2 épreuves parmi 4 en fin d'année ; un protocole qui regroupe toutes les activités est refusé. Pour le faire valider : créer un protocole par combinaison de 2 épreuves (méthode indiquée par le correspondant iPackEPS d'Aix-Marseille), répartir les élèves dans ces protocoles <strong>en début d'année</strong>, puis soumettre les protocoles à la commission académique.</p>
<p>Pour la session 2027, vérifiez cette consigne dans le bulletin académique EPS de votre académie dès sa parution.</p>"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_eleve_arrivant:
                texte_brut = """<h3>📋 ÉLÈVE ARRIVANT EN COURS D'ANNÉE (EXAMEN)</h3>
<p><strong>Le point à ne pas manquer :</strong> si l'élève arrive <strong>après</strong> l'association des candidats aux protocoles, il n'a pas de protocole et n'apparaît dans aucun lot. Il faut repasser par Cyclades, puis redistribuer.</p>
<ol>
  <li><strong>[Étape 1]</strong> Dans <strong>Cyclades</strong>, lui affecter un protocole.</li>
  <li><strong>[Étape 2]</strong> Dans <strong>Santorin</strong>, procéder à une nouvelle distribution automatique des lots : l'élève apparaît alors dans le lot de son enseignant.</li>
</ol>"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_apsa_etablissement_vs_nationale:
                texte_brut = """<h3>⚠️ ERREUR DE SAISIE : APSA ÉTABLISSEMENT VS LISTE NATIONALE (BAC GT)</h3>
<p><strong>Le problème :</strong> Déclarer une activité en "APSA établissement" au lieu de l'activité de la "liste nationale" bloque la validation du protocole par iPackEPS et fausse les statistiques académiques sur Cyclades.</p>
<p><strong>Procédure de résolution exacte :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Retournez dans le module <strong>[Dossiers] > [Dossier EPS] > [APSA]</strong>.</li>
  <li><strong>[Étape 2]</strong> Sélectionnez dans le tableau de gauche l'activité de la liste nationale correspondante (ex: <em>[Courses]</em>).</li>
  <li><strong>[Étape 3]</strong> Déclarez-la certificative en Lycée pour remplacer l'APSA établissement erronée.</li>
</ol>"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_verrouiller_lot:
                texte_brut = """<h3>🔒 VERROUILLAGE D'UN LOT DE CORRECTION SUR SANTORIN</h3>
<p><strong>Principe :</strong> Une fois la saisie de toutes les notes et des statuts terminée, vous devez verrouiller votre lot pour figer les données avant transmission.</p>
<p><strong>Procédure :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Depuis votre espace de correction sur Santorin, accédez au lot concerné.</li>
  <li><strong>[Étape 2]</strong> Revérifiez que toutes vos notes et statuts d'absence sont correctement saisis.</li>
  <li><strong>[Étape 3]</strong> Validez l'action de clôture/verrouillage du lot en bas de l'interface.</li>
</ol>
📺 Tutoriel associé : Verrouiller_lot_santorin.mp4"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_deverrouiller_lot:
                texte_brut = """<h3>🔒 CADENAS ET DÉVERROUILLAGE DE LOT SUR SANTORIN</h3>
<p><strong>Règle d'or absolue :</strong> L'enseignant correcteur n'a AUCUN droit ni habilitation pour déverrouiller lui-même un lot de copies numériques fermé sur Santorin.</p>
<p><strong>Procédure de déverrouillage (Direction) :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Signalez l'erreur à votre Chef d'établissement ou au secrétariat d'examen.</li>
  <li><strong>[Étape 2]</strong> Le chef d'établissement se connecte à son portail Santorin et ouvre <strong>[Correction] &gt; [Liste des lots]</strong>.</li>
  <li><strong>[Étape 3]</strong> Elle clique directement sur le cadenas pour le basculer de "fermé" à "ouvert".</li>
</ol>
<p><em>Ne contactez pas la DEC pour cela : le déverrouillage fait partie des prérogatives du chef d'établissement.</em></p>
📺 Tutoriel associé : Deverrouiller_lots_santorin.mp4"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_dispense_totale:
                texte_brut = """<h3>🏥 ÉLÈVE INAPTE SUR TOUTE LA PÉRIODE DE CERTIFICATION : QUE SAISIR ?</h3>
<p><strong>Dans Santorin :</strong> sur la fiche de l'élève, choisissez le statut <strong>« Dispensé » (DI)</strong> pour <strong>chacune des APSA</strong> du protocole (DI + DI + DI en bac, DI + DI en CAP), puis écrivez dans le champ <strong>Appréciations</strong> la mention « inapte à l'année ». Cliquez sur <strong>[Enregistrer]</strong>.</p>
<p><strong>À ne pas confondre :</strong> « Dispensé » (inaptitude médicale justifiée par un certificat) n'est pas « Absent ». Une absence non justifiée donne 0/20 ; une dispense ne donne aucune note.</p>
<p><strong>Certificat médical :</strong> il se déclare et se dépose dans iPackEPS, menu <strong>[Mes Élèves] &gt; [Visualisation]</strong>, onglet <strong>[Inaptitudes]</strong> ; il sera contrôlé par la commission académique.</p>
<p><strong>Aucune note n'est saisie dans iPackEPS :</strong> les notes et les statuts d'examen se saisissent uniquement dans Santorin.</p>"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_exclusion:
                texte_brut = """<h3>⚠️ ÉLÈVE EXCLU DE L'ÉTABLISSEMENT PENDANT LA PÉRIODE D'ÉVALUATION</h3>
<p>Un candidat exclu de l'établissement, qui n'a pas pu se présenter à l'épreuve pour cette raison, est <strong>dispensé</strong> de l'épreuve : son exclusion pendant la période d'évaluation constitue un cas de force majeure. On ne lui met pas zéro.</p>"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_aucun_eleve:
                texte_brut = """<h3>⚠️ PROBLÈMES D'IMPORT SIÈCLE / ARENA À LA RENTRÉE</h3>
<p><strong>Origine du blocage :</strong> Le message "Aucun élève dans cet établissement" provient généralement d'un décalage de synchronisation entre la base administrative (SIÈCLE) et le portail ARENA.</p>
<p><strong>Procédure de résolution :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Assurez-vous auprès du secrétariat que la bascule administrative de rentrée a bien été validée au niveau académique.</li>
  <li><strong>[Étape 2]</strong> Rendez-vous dans <strong>[Dossiers] > [Dossier EPS] > [Élèves]</strong>.</li>
  <li><strong>[Étape 3]</strong> Cliquez sur le bouton pour lancer une actualisation manuelle de l'importation.</li>
</ol>
📺 Tutoriel associé : Import_automatique_eleves.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_referentiels_rentree:
                texte_brut = """<h3>📋 CONFIGURATION DES RÉFÉRENTIELS ET APSA CERTIFICATIVES (RENTRÉE)</h3>
<p><strong>Impératif de septembre :</strong> Dès la rentrée, vous devez configurer les APSA certificatives de vos classes de lycée.</p>
<p><strong>Procédure iPackEPS :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Accédez au menu <strong>[Dossiers] > [Dossier EPS] > [APSA]</strong>.</li>
  <li><strong>[Étape 2]</strong> Cochez les champs d'apprentissage correspondant à votre établissement.</li>
  <li><strong>[Étape 3]</strong> Cochez les épreuves retenues pour vos cycles de certification annuels.</li>
</ol>
📺 Tutoriel associé : Depot_referentiels_iPackEPS.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_deplacer_candidat:
                texte_brut = """<h3>📋 DÉPLACER UN CANDIDAT D'UN LOT À UN AUTRE DANS SANTORIN</h3>
<p><strong>Qui :</strong> le chef d'établissement, ou l'enseignant référent Santorin de l'établissement. Un enseignant qui n'est pas référent ne peut pas le faire lui-même.</p>
<p><strong>Chemin :</strong> <strong>[Distribution]</strong> > <strong>[Lots]</strong> > <strong>[Candidats]</strong> > <strong>[Déplacer vers un lot existant]</strong>.</p>
📺 Tutoriel associé : Deplacer_eleves_lots_santorin.mp4"""
                badge, color_card = "📊 EXAMENS", "santorin-card"

            elif est_sss_projet_sans_groupe:
                texte_brut = """<h3>🧩 PROJET ANNUEL SSS : « AUCUN GROUPE DE TYPE SSS » OU « AUCUNE APSA ASSOCIÉE »</h3>
<p><strong>Ce n'est pas un bug :</strong> les rubriques [Projets Annuels SSS] et [Bilan SSS] ne s'activent que si iPackEPS trouve au moins un groupe dont le <strong>type est SSS</strong>, avec <strong>une APSA associée</strong>. Un groupe créé avec le type EPS ne compte pas : inutile d'essayer cette voie.</p>
<p><strong>Vérifications à faire dans l'ordre :</strong></p>
<ol>
  <li><strong>[Étape 1] Le type SSS vous est-il proposé ?</strong> Dans <strong>[Dossiers] > [Dossier EPS] > [Groupes]</strong>, ouvrez votre groupe de section et regardez son type. Si le type [SSS] n'est pas proposé ou est refusé, la cause est là : ce type est bloqué par défaut tant que le recteur n'a pas validé l'ouverture de la section et que le responsable iPackEPS de l'académie n'a pas activé votre établissement (liste mise à jour chaque année). Faites alors un simple signalement par mail à votre responsable iPackEPS ou à votre IPR pour que l'établissement soit activé.</li>
  <li><strong>[Étape 2] Une seule APSA par groupe SSS.</strong> iPackEPS n'accepte qu'une APSA par groupe SSS. Si votre section travaille plusieurs activités, créez manuellement une APSA portant le nom de l'ensemble (par exemple « Football-Musculation ») dans <strong>[Dossiers] > [Dossier EPS] > [APSA]</strong>, puis associez-la au groupe SSS.</li>
  <li><strong>[Étape 3] La bonne année scolaire.</strong> Les groupes ne sont pas reconduits d'une année sur l'autre : ils doivent être reconfigurés à chaque rentrée, puis les élèves répartis dedans (la liste des APSA, elle, est conservée). Vérifiez sur le tableau de bord que vous êtes bien sur l'année en cours.</li>
  <li><strong>[Étape 4] Terminer le Dossier EPS avant le projet.</strong> Le projet de section reprend les élèves placés dans la SSS, les créneaux SSS de l'emploi du temps et les professeurs qui encadrent. Complétez donc groupes, APSA, élèves, équipements sportifs et emploi du temps, puis retournez dans <strong>[Dossiers] > [Dossier SSS] > [Projet Annuel]</strong>.</li>
</ol>
<p><strong>Si tout est conforme et que le message persiste :</strong> écrivez à votre responsable iPackEPS en précisant le nom du groupe, son type et l'APSA associée.</p>
📺 Tutoriel associé : Gestion_groupes_iPackEPS.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_sss_bloque:
                texte_brut = """<h3>⚠️ BLOCAGE CRÉATION GROUPE SSS</h3>
<p><strong>Règle institutionnelle :</strong> La création d’un groupe de type SSS nécessite obligatoirement que le recteur ait validé la demande. Par défaut, iPackEPS bloque la création de ce type de groupe.</p>
<p><strong>Si cela fonctionnait l'an dernier :</strong> ce n'est pas un problème de configuration de votre côté. Chaque année, le responsable iPackEPS de votre académie met à jour la liste des sections sportives autorisées ; tant que votre établissement n'est pas réactivé, le type SSS reste refusé (alors que d'autres types de groupes restent possibles).</p>
<p><strong>Procédure de déblocage :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Vérifiez que le recteur a bien validé la demande d'ouverture de votre section sportive.</li>
  <li><strong>[Étape 2]</strong> Faites un simple signalement par e-mail à votre responsable iPackEPS ou à votre IPR pour que votre établissement soit activé dans le système.</li>
</ol>
📺 Tutoriel associé : Gestion_groupes_iPackEPS.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"
                
            elif est_ressaisie_rentree:
                texte_brut = """<h3>🔄 FAUT-IL TOUT RESAISIR CHAQUE ANNÉE DANS iPACKEPS ?</h3>
<p><strong>Règle d'or iPackEPS :</strong> <strong>NON, il ne faut pas tout resaisir !</strong> L'essentiel des données saisies l'année précédente est automatiquement conservé par l'application.</p>
<p><strong>Ce qui est conservé :</strong></p>
<ul>
  <li>Les données générales de l'établissement et la structure globale.</li>
  <li>Vos compétences, spécialités sportives et l'historique des référentiels.</li>
  <li>La liste générale des APSA programmées.</li>
</ul>
<p><strong>Ce qu'il faut actualiser (ou réinitialiser) pour la rentrée :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Votre service et vos fonctions (remis à zéro à chaque rentrée : nombre d'heures, décharges, choix du rôle de coordonnateur).</li>
  <li><strong>[Étape 2]</strong> L'équipe EPS (actualisation de la liste des collègues connectés).</li>
  <li><strong>[Étape 3]</strong> L'organisation des classes et l'importation des nouveaux élèves.</li>
  <li><strong>[Étape 4]</strong> Les dates de séquences des APSA et la configuration des groupes pour l'année en cours.</li>
</ol>
📺 Tutoriel vidéo associé : Manipulations_Nouvelle_Annee_iPackEPS.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_creation_groupe:
                texte_brut = """<h3>👥 CRÉATION DE GROUPES INTER-CLASSES (EX: 2 GROUPES DE 24 POUR 48 ÉLÈVES)</h3>
<p><strong>Principe iPackEPS :</strong> iPackEPS gère les groupes d'enseignement en s'appuyant sur structures importées. Pour répartir vos élèves de deux classes (ex: 32 et 16) en deux groupes équilibrés de 24, la gestion des effectifs se fait via la ventilation des listes d'élèves.</p>
<p><strong>Procédure exacte :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Allez dans le module <strong>[Dossiers] > [Dossier EPS] > [Classes / Groupes]</strong> pour vérifier que vos classes d'origine (Terminale) sont bien toutes importées.</li>
  <li><strong>[Étape 2]</strong> Créez vos deux structures de groupes personnalisées (ex: <em>Groupe EPS 1</em> et <em>Groupe EPS 2</em>) en leur assignant le niveau Terminale.</li>
  <li><strong>[Étape 3]</strong> Rendez-vous dans le sous-menu d'affectation des élèves (ou module de répartition des effectifs selon votre version).</li>
  <li><strong>[Étape 4]</strong> Sélectionnez tour à tour les élèves de vos classes d'origine pour les basculer et les répartir manuellement dans <em>Groupe EPS 1</em> (24 élèves) et <em>Groupe EPS 2</em> (24 élèves) jusqu'à épuisement des effectifs.</li>
</ol>
📺 Tutoriel associé : affecter_eleves_dans_groupes.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_unss:
                texte_brut = """<h3>🛑 RESTRICTION DOCUMENTAIRE - DISPOSITIFS UNSS</h3>
<p><strong>Règlement :</strong> Pour des raisons de droits d'auteur, aucun texte, circulaire ou document spécifique à l'UNSS ne figure dans la base de cet assistant.</p>
<p><strong>Recommandation :</strong> Pour toute question relative aux équivalences (Jeunes Juges, podiums), veuillez vous référer directement aux textes officiels en vigueur ou consulter votre hiérarchie.</p>"""
                badge, color_card = "⚖️ TEXTES OFFICIELS", "securite-card"

            elif est_gestion_sss_ou_sport:
                texte_brut = """<h3>⚙️ GESTION TECHNIQUE ET ADMINISTRATIVE DES SSS ET SPORT-ÉTUDES</h3>
<p><strong>Règle fondamentale :</strong> iPackEPS distingue rigoureusement la gestion administrative des SSS de la configuration des groupes Sport-Études.</p>
<p><strong>Procédure 1 : Gestion administrative des SSS</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Accédez à <strong>[Dossiers] > [Dossier SSS]</strong>.</li>
  <li><strong>[Étape 2]</strong> Complétez les ouvertures, projets annuels ou bilans.</li>
</ol>
<p><strong>Procédure 2 : Configuration des groupes Sport-Études</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Accédez à <strong>[Dossiers] > [Dossier EPS] > [Groupes]</strong>.</li>
  <li><strong>[Étape 2]</strong> Affectez vos élèves dans l'onglet <strong>[Mes Élèves]</strong>.</li>
</ol>
📺 Tutoriel associé : Configurer_Classes_Sports_Etudes.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_eppcs:
                # Réponse rédigée par T. Armant et confirmée par un collègue (oct. 2026) : aucun dépôt EPPCS en Première, référentiels l'année suivante.
                # Non issue d'un texte officiel : à revoir si iPackEPS ou l'IA-IPR indiquent autre chose.
                texte_brut = """<h3>📋 EPPCS (ENSEIGNEMENT DE SPÉCIALITÉ) : RÈGLE DE PREMIÈRE</h3><p><strong>Règle fondamentale :</strong> L'EPPCS (Éducation Physique, Pratiques et Culture Sportives) est un enseignement de spécialité de la voie générale. Il ne fonctionne <strong>pas par CCF</strong> et ne relève pas du tronc commun géré par iPackEPS.</p><p><strong>Procédure en classe de Première :</strong></p><ol><li><strong>[Étape 1]</strong> Aucune commission académique de certification et <strong>aucun dépôt de fiches certificatives</strong> de type CCF n'est attendu en classe de Première pour cette spécialité.</li><li><strong>[Étape 2]</strong> Vous ne devez absolument rien déposer sur iPackEPS concernant l'EPPCS en Première. Les référentiels de l'EPPCS devront être déposés sur IPACKEPS l'année d'après</li><li><strong>[Étape 3]</strong> L'évaluation certificative interviendra exclusivement en fin de classe de Terminale sous forme d'une épreuve terminale nationale (écrit + oral avec prestation physique).</li></ol>"""
                badge, color_card = "🛠️️ ASSISTANCE iPACKEPS", "general-card"

            elif est_dossier_peda:
                texte_brut = """<h3>📂 ACCÈS AUX RESSOURCES ET DOSSIERS PÉDAGOGIQUES</h3>
<p><strong>Emplacement :</strong> Les documents et cadrages pédagogiques de référence sont centralisés dans l'onglet <strong>[Sécurité & Cadre Réglementaire / Pédagogie]</strong> de l'application.</p>
<p><strong>Rappel d'usage :</strong> Pour interroger le Hub sur les programmes, utilisez des mots-clés ciblés (ex: programmes, cycles, compétences).</p>"""
                badge, color_card = "📚 ESPACE PÉDAGOGIQUE", "general-card"

            elif est_dates_ccf:
                texte_brut = """<h3>📅 CONFIGURATION DES DATES DE CCF ET DES SÉQUENCES</h3>
<p><strong>Principe iPackEPS :</strong> Pour que les protocoles de certification de vos classes soient valides, vous devez définir les dates de vos séquences d'enseignement et d'évaluation pour chaque groupe.</p>
<p><strong>Procédure exacte :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Connectez-vous à iPackEPS via le portail ARENA.</li>
  <li><strong>[Étape 2]</strong> Allez dans le menu <strong>[Dossiers] > [Dossier EPS] > [Séquences]</strong> (ou <strong>[Protocoles]</strong> selon l'affichage).</li>
  <li><strong>[Étape 3]</strong> Sélectionnez le groupe ou la classe concernée.</li>
  <li><strong>[Étape 4]</strong> Saisissez les dates de début et de fin pour chaque séquence ou période de CCF.</li>
  <li><strong>[Étape 5]</strong> Enregistrez vos modifications.</li>
</ol>
📺 Tutoriel associé : Saisie_protocoles_iPackEPS.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"
                
            elif est_equipe_eps:
                texte_brut = """<h3>👥 ACTUALISATION DE L'ÉQUIPE EPS (ENSEIGNANT MANQUANT)</h3>
<p><strong>Règle institutionnelle :</strong> Il est strictement impossible de créer "manuellement" un profil enseignant (en tapant son nom) dans iPackEPS. Les comptes remontent obligatoirement de la base académique (STS-Web).</p>
<p><strong>Procédure de mise à jour :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Allez dans le menu <strong>[Dossiers] > [Dossier EPS] > [Équipe EPS]</strong>.</li>
  <li><strong>[Étape 2]</strong> Cliquez sur le bouton d'actualisation ou d'importation des enseignants.</li>
  <li><strong>[Étape 3]</strong> Si l'enseignant n'apparaît toujours pas (cas très fréquent en cité scolaire), c'est que le secrétariat de l'établissement ne l'a pas affecté à la bonne structure dans <strong>STS-Web</strong>. Contactez votre direction pour régulariser l'affectation.</li>
</ol>
📺 Tutoriel associé : Actualisation_equipe_classes.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"

            elif est_doc_synthese:
                texte_brut = """<h3>⚠️ FICHIER SYNTHÈSE ÉTABLISSEMENT (« DOC SYNTHÈSE ») ET BLOCAGE À 97%</h3>
<p><strong>De quoi s'agit-il ?</strong> C'est le document officiel académique qui récapitule les protocoles d'évaluation de votre établissement. Il n'y a pas de modèle à remplir : il se présente comme un export PDF généré automatiquement ou une trame tableur fournie par la DEC.</p>
<p><strong>Explication du message d'erreur :</strong> L'affichage "0 0 1 Doc Synthèse en attente" et un dossier bloqué à 97% est un <strong>comportement tout à fait normal</strong> d'iPackEPS. Cela signifie que l'intégralité de vos saisies pédagogiques est correcte.</p>
<p><strong>Que manque-t-il ?</strong> Le système attend simplement le téléversement final du document académique de synthèse (généralement un export PDF officiel ou une trame tableur fournie par la DEC). <strong>Vous ne devez en aucun cas créer un document vous-même.</strong></p>
<p><strong>Procédure de dépôt :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> Récupérez le document officiel généré pour votre établissement.</li>
  <li><strong>[Étape 2]</strong> Allez dans le menu <strong>[Dossiers] > [Dossier EPS] > [Dépôt des référentiels]</strong> (ou [Dépôts]).</li>
  <li><strong>[Étape 3]</strong> Téléversez le fichier. Votre dossier passera alors à 100% et pourra être transmis.</li>
</ol>
📺 Tutoriel associé : Depot_referentiels_iPackEPS.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"
            
            elif est_eleves_inactifs:
                texte_brut = """<h3>📋 GESTION DES ÉLÈVES INACTIFS OU PARTIS</h3>
<p><strong>Règle fondamentale :</strong> Ne cherchez jamais à supprimer, masquer ou décocher manuellement la fiche d'un élève inactif ou parti depuis l'interface ou l'onglet de visualisation. iPackEPS ne comporte aucune option de suppression manuelle individuelle.</p>
<p><strong>Procédure de mise à jour :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> La liste des élèves dans iPackEPS est le reflet strict de la base administrative de l'établissement (SIÈCLE).</li>
  <li><strong>[Étape 2]</strong> L'actualisation de la base administrative (ou un nouvel import / actualisation de la liste des élèves via iPackEPS) régularisera automatiquement l'effectif.</li>
  <li><strong>[Étape 3]</strong> L'élève inactif ou parti disparaîtra alors de vos listes de manière totalement automatisée.</li>
</ol>
<p><strong>Si, après l'import, les élèves inactifs restent affichés « sans groupe » (cas des élèves inactifs dans Pronote) :</strong></p>
<ol>
  <li><strong>[Étape 1]</strong> À l'importation, un groupe « inactif » apparaît comme une classe : repérez-le dans <strong>[Dossiers] > [Dossier EPS] > [Classes]</strong>.</li>
  <li><strong>[Étape 2]</strong> Ouvrez cette classe et retirez-lui la pratique de l'EPS (organisation des classes : mode « classe sans professeur d'EPS », prévu pour les classes qui n'ont pas d'EPS).</li>
  <li><strong>[Étape 3]</strong> Ces élèves ne sont alors plus signalés « sans groupe ». Ils ne sont pas supprimés : ils sont simplement sortis du suivi EPS.</li>
</ol>
📺 Tutoriel associé : Configuration_classes_import_eleves.mp4"""
                badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"
            
            elif demande_concours_q:
                texte_brut = """<h3>🛑 PRÉPARATION DES CONCOURS</h3>
<p>Le hub ne traite pas de la préparation des concours (Capeps, agrégation, CRPE) : programme, épreuves, sujets et méthode de travail ne figurent pas dans ses bases.</p>
<p>Pour préparer un concours, appuyez-vous sur les pages officielles du concours (https://www.devenirenseignant.gouv.fr) et sur les rapports de jury publiés pour chaque session.</p>
<p>Je peux en revanche vous répondre sur les conditions d'accès au concours (diplôme, session), le recrutement contractuel et le parcours de formation.</p>"""
                badge, color_card = "⚖️ HORS PÉRIMÈTRE TECHNIQUE", "securite-card"

            elif est_question_pedagogique:
                texte_brut = """<h3>🛑 CONTENU DIDACTIQUE OU DE SÉANCE</h3>
<p>Je ne suis pas autorisé à produire des fiches didactiques ou des contenus de séance : je pourrais me tromper, et votre travail en serait impacté.</p>
<p>Pour ces contenus, appuyez-vous sur les ressources de votre académie (site disciplinaire EPS, formations, inspection) et sur les ressources nationales d'Éduscol.</p>
<p>Je peux en revanche vous répondre sur le cadre : champ d'apprentissage d'une activité, AFL / AFLP, programmes, sécurité, responsabilité, examens et iPackEPS.</p>"""
                badge, color_card = "⚖️ HORS PÉRIMÈTRE TECHNIQUE", "securite-card"

            # ==================================================================
            # 6. GESTION DE LA RÉPONSE DE L'IA (LLM) SI AUCUN DISJONCTEUR NE S'EST ACTIVÉ
            # ==================================================================
            else:
                besoin_ia = True

            # ==================================================================
            # 5 bis. ARBITRE DES RÉPONSES EN DUR
            # ✅ AJOUT : une réponse en dur se déclenche sur des mots-clés. Elle partait donc aussi quand la question
            # portait sur AUTRE CHOSE (ex. « au stade sans wifi, est-ce que je perds mes notes ? » recevait
            # « iPackEPS n'est pas un carnet de notes » ; « puis-je supprimer un élève dispensé toute l'année ? »
            # recevait la fiche sur le statut DISP). Un contrôle très court demande à l'IA si la réponse en dur
            # traite bien la demande. Si non, la question part à la recherche documentaire. En cas d'erreur du
            # contrôle, la réponse en dur est conservée (comportement d'avant).
            # ==================================================================
            # Les réponses relues du catalogue ont déjà un déclencheur ciblé et une source.
            # L'arbitre pouvait les écarter (B4/F6), puis réintroduire une règle erronée
            # par génération libre. Garder ce contrôle pour les anciens disjoncteurs seuls.
            # Les trois contextes documentaires : une réponse héritée va aux fiches,
            # sans payer un arbitre avant la rédaction et une éventuelle correction.
            if (mode in ("examens", "ipack", "textes") and not besoin_ia and not reponse_documentee
                    and texte_brut and openai_api_key and not est_question_trop_courte
                    and not est_mauvais_onglet and not demande_precision and not demande_concours_q):
                besoin_ia = True
                texte_brut = ""
            if mode not in ("examens", "ipack", "textes") and (not besoin_ia) and not reponse_documentee and texte_brut and openai_api_key and not est_question_trop_courte and not est_mauvais_onglet and not demande_precision:
                try:
                    _resume_dur = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", texte_brut)).strip()[:900]
                    _verdict = llm_reponse.complete(
                        "Tu contrôles un assistant destiné aux professeurs d'EPS.\n"
                        "QUESTION DU PROFESSEUR :\n" + prompt + "\n\n"
                        "RÉPONSE TOUTE PRÊTE ENVISAGÉE :\n" + _resume_dur + "\n\n"
                        "Cette réponse toute prête traite-t-elle précisément ce que le professeur demande "
                        "(même sujet ET même difficulté) ?\n"
                        "Réponds NON si la question porte sur un autre problème, sur un message d'erreur, un cas particulier "
                        "ou une conséquence que la réponse toute prête n'aborde pas, ou si elle ne répond pas à ce qui est demandé.\n"
                        "Réponds par un seul mot : OUI ou NON."
                    ).text.strip().upper()
                    if _verdict.startswith("NON"):
                        reponse_en_dur_ecartee = _resume_dur[:90]
                        texte_brut = ""
                        besoin_ia = True
                        origine_reponse = "ia"
                except Exception as e_arbitre:
                    print(f"Erreur de l'arbitre des réponses en dur : {e_arbitre}")

            if besoin_ia and openai_api_key and not extraits_doc:
                extraits_doc, sources_consultees, fiches_diag, erreur_rag = _recherche_documentaire(defer_exclusivity=_orientation_active)

            if besoin_ia and (erreur_rag or not extraits_doc):
                texte_brut = ("<h3>DOCUMENTATION INSUFFISANTE</h3><p>La recherche n'a pas fourni "
                              "un contexte exploitable. Précisez le diplôme, la session, le logiciel et le message exact "
                              "si la question porte sur une saisie. Je ne peux pas confirmer une procédure ou un code "
                              "sans les documents correspondants.</p>")
                badge, color_card = 'DOCUMENTATION INSUFFISANTE', 'general-card'
                besoin_ia = False
                sources_consultees = []

            if besoin_ia:
                if contexte_actif == "college" and mode != "textes":
                    badge, color_card = "📚 COLLÈGE & CONTRÔLE CONTINU (LSU)", "general-card"
                elif mode == "examens":
                    badge, color_card = "📊 EXAMENS", "santorin-card"
                elif mode == "ipack":
                    badge, color_card = "🛠️ ASSISTANCE iPACKEPS", "general-card"
                else:
                    badge, color_card = "⚖️ SÉCURITÉ, JURIDIQUE & PÉDAGOGIE", "securite-card"

                if mode == "textes":
                    directive_onglet = """
                    3. ⚖️ SPÉCIFICITÉ ONGLET TEXTES, SÉCURITÉ ET PÉDAGOGIE :
                        - 🧠 ARBITRAGE D'INTENTION (TRÈS IMPORTANT) :
                            * 📚 SI la question porte sur le CADRE PÉDAGOGIQUE (programmes, champs d'apprentissage, AFL / AFLP) : réponds à partir des passages. Ne produis JAMAIS de fiche didactique, de contenu de séance, de cycle ni d'exercice : réponds alors « Je ne suis pas autorisé à produire des fiches didactiques ou des contenus de séance : je pourrais me tromper, et votre travail en serait impacté. »
                            * ⚖️ SI la question est JURIDIQUE ou SÉCURITAIRE (Accident, APPN, litige) : Traite d'abord la situation demandée. N'ajoute les régimes de responsabilité et l'art. L. 911-4 que si la question les appelle et si les passages transmis les étayent.
                            * 👔 SI la question concerne la CARRIÈRE (Inspection, note) : Applique le droit de la fonction publique, sans mentionner l'art. L. 911-4.
                        - OBLIGATIONS ET CONSEILS : respecter le caractère impératif ou recommandé des sources. Un enseignant requis ne devient pas une simple recommandation ; casque/gilet ont des conditions routières précises. Distinguer déplacement à vélo et pratique sportive de VTT avant d'appliquer un protocole APPN.
                        - DOCTRINE APPN : appliquer les exigences de sécurité de l'activité et le protocole académique. Un registre EPI concerne les équipements qui y sont soumis, pas toute activité de pleine nature. Ne pas inventer un taux national du second degré.
                    """
                elif mode == "examens":
                    directive_onglet = "3. 📊 SPÉCIFICITÉS EXAMENS & SANTORIN : Traite précisément le problème d'examen (Bac, CAP, dispenses, CAHPN)."
                elif mode == "ipack":
                    directive_onglet = "3. 🛠️ ASSISTANCE TECHNIQUE iPACKEPS : Donne la procédure technique exacte en précisant les menus réels ([Dossiers] > [Dossier EPS] > ...)."
                else:
                    directive_onglet = ""

                if mode != "textes":
                    bloc_video_consigne = """
                    📺 TUTO VIDÉO (DÉCLENCHEURS STRICTS) :
                    - VIDÉO DE LA FICHE : si la fiche du contexte sur laquelle repose ta réponse contient une ligne « - Vidéo : » suivie d'une adresse, termine ta réponse par « 📺 Tutoriel associé : » suivi de cette adresse, recopiée telle quelle. Une seule vidéo, celle de la fiche utilisée, jamais celle d'une autre fiche.
                    - Ne cite un tutoriel vidéo QUE si son nom correspond clairement à la manipulation que ta réponse explique. Dans le doute, ou si ta réponse n'est pas une manipulation dans un logiciel (règle, explication, réponse négative, renvoi vers un service), n'en cite AUCUN : un tutoriel sans rapport induit le collègue en erreur. Jamais plus d'un tutoriel. Liste officielle des fichiers (import_eleves_pronote.mp4, Configuration_classes_import_eleves.mp4, affecter_eleves_dans_groupes.mp4, Generer_importer_fichier_groupes_cyclades.mp4, verification_affectation_protocoles_cyclades.mp4, creer_convocations_enseignants.mp4, Distribution_lots_santorin.mp4, Distribution_manuelle_lots_santorin.mp4, Saisie_notes_Santorin.mp4, Verrouiller_lot_santorin.mp4, Deverrouiller_lots_santorin.mp4, Ajouter_evaluateur_lot_santorin.mp4, Depot_referentiels_iPackEPS.mp4, Saisie_protocoles_iPackEPS.mp4, Protocoles_adaptes_iPackEPS.mp4, Gestion_groupes_iPackEPS.mp4 (gestion des groupes EPS/AS/SSS), Sequences_apprentissage_groupes.mp4 (séquences d'apprentissage des groupes), Apsa_certificatives_CAP.mp4 (APSA certificatives en CAP), Declaration_projet_APPN.mp4 (déclaration d'un projet APPN), Extraction_notes_Santorin.mp4, Import_documents_glisser_deposer.mp4, Import_automatique_eleves.mp4, Actualisation_equipe_classes.mp4, Gestion_inventaire_EPI_photos.mp4, Controle_dates_CM_CAHPN.mp4, Export_zip_documents_certificatifs.mp4, Export_profs_externes_cyclades.mp4, EDT_Introduction.mp4, EDT_Creation_Suppression.mp4, EDT_Semaines_A_B.mp4, EDT_Verification_Alertes.mp4, Manipulations_Nouvelle_Annee_iPackEPS.mp4).
                    """
                else:
                    bloc_video_consigne = ""

                # ✅ CHAMPS D'APPRENTISSAGE : l'IA se trompait de champ dès que la question citait plusieurs activités
                # (« badminton, tennis de table et escalade : même champ »). Le code reconnaît donc lui-même les activités
                # citées et donne leur champ à l'IA, qui n'a plus à deviner.
                faits_champs = ""
                # ✅ FAITS PAR EXAMEN : lus dans config/faits_par_examen.txt (fichier à mettre à jour chaque année, hors du programme).
                # On donne à l'IA les faits de l'examen dont parle la question (ou, à défaut, du public choisi), pour qu'elle ne
                # serve plus la règle d'un autre examen (ex. l'arrondi du bac pro pour le bac général).
                try:
                    import unicodedata as _ud2
                    _qs = "".join(ch for ch in _ud2.normalize("NFD", prompt.lower()) if _ud2.category(ch) != "Mn")
                    _niv = str(niveau_actuel_form).lower()
                    _exams = []
                    if re.search(r"bac ?pro\b|baccalaureat professionnel|\bbma\b|\bbcp\b", _qs):
                        _exams.append("pro")
                    if re.search(r"\bcap\b", _qs):
                        _exams.append("cap")
                    if re.search(r"bac general|bac techno|baccalaureat general|bac gt\b|bac g\b", _qs):
                        _exams.append("gt")
                    if re.search(r"\b(dnb|brevet|college)\b|(eleves? de|classes? de|mes|nos|les) (sixiemes?|cinquiemes?|quatriemes?|troisiemes?|6e|5e|4e|3e)\b", _qs):
                        _exams.append("dnb")
                    if not _exams and re.search(r"arrondi|note|epreuve|ccf|absen|zero|examen|\bbac\b|ponctuel|inapt|dispens|protocole|haut niveau", _qs):
                        if "coll" in _niv:
                            _exams = ["dnb"]
                        elif "pro" in _niv:
                            _exams = ["pro", "cap"]
                        elif "techno" in _niv or "g\u00e9n" in _niv:
                            _exams = ["gt"]
                    # Les repères de l'EPS obligatoire ne sont pas les textes
                    # de la spécialité EPPCS ni de l'enseignement optionnel.
                    if mode != "textes" and _exams and not re.search(r'\beppcs\b|specialite eps|enseignement.*optionnel', _qs) and not (
                            mode == 'ipack' and re.search(r'export|transfer', _qs)
                                     and re.search(r'pronote|ecoledirecte|ecole.directe', _qs)
                                     and not re.search(r'\bdnb\b|brevet|cyclades|santorin|\bccf\b', _qs)):
                        _rub, _cur = {}, None
                        with open("config/faits_par_examen.txt", encoding="utf-8") as _f_faits:
                            for _l in _f_faits:
                                _l = _l.strip()
                                if not _l or _l.startswith("#"):
                                    continue
                                if _l.startswith("[") and _l.endswith("]"):
                                    _cur = _l[1:-1].lower()
                                    _rub[_cur] = []
                                elif _cur:
                                    _rub[_cur].append("- " + _l)
                        _blocs = ["\n".join(_rub[e]) for e in _exams if _rub.get(e)]
                        if _blocs:
                            faits_champs += ("REPÈRES DOCUMENTAIRES PAR EXAMEN (utiliser uniquement les faits applicables au sujet précis ; une référence de l’EPS obligatoire ne justifie pas l’option ni une procédure logicielle) :\n"
                                             + "\n\n".join(_blocs) + "\n\n")
                except Exception:
                    pass
                verdict_champs = ""
                if not est_college:
                    # ✅ La table « activité → champ » n'est plus écrite dans le code : elle est lue dans config/activites_champs.csv,
                    # un simple fichier à mettre à jour quand la liste nationale change (aucune modification du programme).
                    _APSA_CHAMPS = []
                    try:
                        with open("config/activites_champs.csv", encoding="utf-8") as _f_champs:
                            for _ligne in _f_champs:
                                _ligne = _ligne.strip()
                                if not _ligne or _ligne.startswith("#") or _ligne.lower().startswith("activite"):
                                    continue
                                _a, _, _c = _ligne.partition(";")
                                if _a.strip() and _c.strip().isdigit():
                                    _APSA_CHAMPS.append((_a.strip().lower(), int(_c.strip())))
                    except Exception:
                        _APSA_CHAMPS = []
                    import unicodedata as _ud
                    _q_simple = "".join(ch for ch in _ud.normalize("NFD", prompt.lower()) if _ud.category(ch) != "Mn").replace("\u2019", "'").replace("-", " ")
                    _trouvees = [(nom, ca) for nom, ca in _APSA_CHAMPS if re.search(r"\b" + re.escape(nom), _q_simple)]
                    # ✅ « COURSE EN DURÉE / COURSE DE DURÉE » : le demi-fond, lui, est toujours de la performance (CA1), sans question.
                    # Mais un collègue peut dire « course de durée » en pensant performance (c'est alors du demi-fond, CA1)
                    # ou entretien de soi (course en durée, CA5). Pour un dépôt, la fiche explique les deux objets.
                    _q_simple = _q_simple.replace("course de duree", "course en duree")
                    # « CC5 » mis pour CA5 ; « la durée » pour le CA5 : c'est la course en durée.
                    _q_simple = re.sub(r"\bcc ?([1-5])\b", r"ca\1", _q_simple)
                    if re.search(r"\bca ?5\b|champ 5", _q_simple) and "course en duree" not in _q_simple:
                        _q_simple = re.sub(r"\b(?:de la |la )?duree\b", "course en duree", _q_simple, count=1)
                    _trouvees = [(nom, ca) for nom, ca in _APSA_CHAMPS if re.search(r"\b" + re.escape(nom), _q_simple)]
                    if any(nom == "course en duree" for nom, _ca in _trouvees):
                        if re.search(r"performance|\bca ?1\b|champ 1|chrono", _q_simple) and not re.search(r"entretien|\bca ?5\b|champ 5", _q_simple):
                            # performance mesurée : c'est du demi-fond (champ 1)
                            _vues, _nouv = set(), []
                            for nom, ca in _trouvees:
                                if nom == "course en duree":
                                    nom, ca = "demi fond", 1
                                if nom not in _vues:
                                    _vues.add(nom)
                                    _nouv.append((nom, ca))
                            _trouvees = _nouv
                            if len(_trouvees) < 2 and not re.search(r"depos|depot|fca|referentiel", _q_simple):
                                verdict_champs = ("<p><strong>Courir pour réaliser une performance mesurée, c'est du demi-fond : champ 1.</strong> "
                                                  "La course en durée proprement dite vise l'entretien de soi et relève du champ 5.</p>"
                                                  "<p>Dans votre question, il s'agit donc d'une seule et même activité (le demi-fond) : elle ne compte que pour une épreuve du protocole, "
                                                  "à compléter par des activités d'autres champs.</p>")
                    if verdict_champs and not _faithful_trial:
                        pass
                    elif len(_trouvees) >= 2:
                        _par_champ = {}
                        for nom, ca in _trouvees:
                            _par_champ.setdefault(ca, []).append(nom)
                        _lignes = [f"- {nom} : champ d'apprentissage {ca}" for nom, ca in _trouvees]
                        _memes = [" et ".join(noms) + f" (champ {ca})" for ca, noms in _par_champ.items() if len(noms) > 1]
                        # « remplacer le volley par le badminton » : les deux activités ne sont pas évaluées ensemble.
                        _remplacement = bool(re.search(r"remplac|a la place|substitu|changer .{0,40}(?:pour|par|contre)|au lieu d", _q_simple))
                        if _memes and _remplacement:
                            _concl = ("Question de REMPLACEMENT d'une activité par une autre : " + " ; ".join(_memes)
                                      + ". Remplacer l'une par l'autre conserve le même champ d'apprentissage dans l'ensemble certificatif ; "
                                      "ne pas écrire qu'elles seraient évaluées ensemble ni que le remplacement est impossible pour cette raison.")
                        elif _memes:
                            _concl = "Activités du MÊME champ : elles ne peuvent pas compter comme deux épreuves de l’ensemble certificatif individuel ordinaire : " + " ; ".join(_memes) + ". Cette limite individuelle n’interdit pas le dépôt de plusieurs FCA pour la même activité ; utiliser la source académique pour la procédure de dépôt."
                        else:
                            _concl = "Ces activités relèvent de champs DIFFÉRENTS. Ce constat concerne uniquement la diversité des champs : il ne prouve ni la validité du protocole complet ni une procédure de dépôt de FCA ou de déclaration dans iPackEPS. Pour une question de dépôt, distinguer les activités et utiliser seulement une procédure documentée pour chacune."
                        # Question du type « ces activités dans le même protocole, est-ce possible ? » : le verdict est calculé
                        # ici et remplace la réponse de l'IA, qui se trompait encore de champ malgré les faits fournis.
                        # Message long ou portant sur une manipulation (liste des APSA, référentiel, groupes) : ce n'est pas une question
                        # « ces deux activités dans le même protocole ? ». Le verdict en dur répondait alors à côté (courses / relais, boîte d'assistance).
                        # « Impossible de mettre le demi-fond comme APSA certificative » (boîte d'assistance) : « impossible » contient
                        # « possible », et déclarer ou cocher une APSA certificative est une manipulation, laissée aux fiches.
                        if (len(_q_simple) <= 260 and not _remplacement and not re.search(r"fca|referentiel|depos|depot|liste|menu deroulant|apsa etablissement|niveau|groupe|certificativ|coch|case|declar", _q_simple)
                                and re.search(r"protocole|ensemble certificatif|meme |(?<!im)possible|valable|ca passe|compatible", _q_simple)):
                            _detail = " ; ".join(f"{nom} (champ {ca})" for nom, ca in _trouvees)
                            if _memes:
                                verdict_champs = ("<p><strong>Pas pour un même candidat :</strong> " + " ; ".join(_memes) + " relèvent du même champ d'apprentissage. "
                                                  "En CCF ordinaire, l'ensemble certificatif d'un candidat comporte des activités de champs d'apprentissage différents : "
                                                  "il ne peut pas retenir deux épreuves du même champ. Le protocole de l'établissement peut en revanche proposer "
                                                  "plusieurs ensembles certificatifs, et ces activités peuvent figurer dans des ensembles différents.</p>"
                                                  "<p>Champs des activités citées : " + _detail + ".</p>")
                            elif re.search(r"pas d.accord|desaccord|refuse|conteste|s.oppose|veut (?:ajouter|mettre|remplacer)|prefere", _q_simple):
                                # Deux collègues proposent chacun une activité : ce n'est pas un refus de la commission.
                                verdict_champs = ("<p><strong>Les deux propositions sont compatibles au regard des champs :</strong> ces activités relèvent de champs d'apprentissage différents ; "
                                                  "elles peuvent figurer ensemble dans l'ensemble certificatif ordinaire d'un candidat, dont les trois épreuves relèvent de trois champs distincts au bac GT.</p>"
                                                  "<p>Il faut aussi vérifier les autres conditions : au moins deux activités de la liste nationale, ainsi que les référentiels et les conditions de validation applicables. "
                                                  "La différence des champs ne valide pas à elle seule les activités ni le protocole.</p>"
                                                  "<p>Le protocole de l'établissement peut aussi proposer plusieurs ensembles certificatifs aux candidats, en tenant compte de leurs besoins, "
                                                  "de leurs acquis et de l'offre de formation du lycée. C'est l'équipe d'EPS de l'établissement qui décline le référentiel national "
                                                  "pour chaque activité proposée à la certification : le choix se fait en équipe, puis le protocole suit le circuit de validation de la commission académique.</p>"
                                                  "<p>Champs des activités citées : " + _detail + ".</p>"
                                                  "<p><small>Source : note de service du 20 février 2026, MENE2531948N, parties 1 et 2.</small></p>")
                            else:
                                verdict_champs = ("<p><strong>OUI :</strong> ces activités relèvent de champs d'apprentissage différents, elles peuvent figurer dans le même protocole d'examen.</p>"
                                                  "<p>Champs des activités citées : " + _detail + ".</p>"
                                                  "<p>Rappel : 3 épreuves de 3 champs différents au baccalauréat, 2 épreuves de 2 champs différents au CAP.</p>")
                        faits_champs = ("FAITS VÉRIFIÉS PAR LE PROGRAMME (ils priment sur tout le reste, ne les contredis jamais) — champs d'apprentissage au lycée des activités citées dans la question :\n"
                                        + "\n".join(_lignes) + "\n" + _concl + "\n")

                # ✅ COLLÈGE : une question sur le zéro ou l'absence recevait la règle des circulaires du CAP et du bac pro.
                # Réservé aux absences à une évaluation : une question de comportement (zéro disciplinaire) relève de la circulaire de 2014.
                if ("coll" in str(niveau_actuel_form).lower() and re.search(r"absen|pas venu|manqu", prompt.lower())
                        and re.search(r"[ée]valu|contr[ôo]le|devoir|note|moyenne|z[ée]ro|\b0\b|rattrap|remplacement", prompt.lower())
                        and not re.search(r"comportement|refus|bavard|insolen|tenue|sanction|punition|discipl|travaill", prompt.lower())):
                    faits_champs += ("FAIT VÉRIFIÉ PAR LE PROGRAMME (il prime sur tout le reste) — la question concerne le COLLÈGE : les circulaires du CAP, "
                                     "du baccalauréat professionnel et du baccalauréat général (« absence non justifiée = zéro ») ne s'appliquent PAS au collège et ne doivent pas être citées. "
                                     "Au collège, on ne met pas zéro pour une absence à une évaluation ordinaire : si la moyenne n'est pas représentative, mention « En attente », "
                                     "évaluations supplémentaires, puis évaluation de remplacement. Le zéro n'est attribué que pour une absence NON justifiée à l'évaluation de remplacement. "
                                     "Pour la session 2027 : note MENE2623194N du 11 septembre 2026 ; pour une autre session, vérifier la référence temporelle dans les fiches. Ne pas citer la note de septembre 2025 comme texte applicable en 2027.\n")

                contexte_complet_ia = f"""
{faits_champs}
CONTEXTE DOCUMENTAIRE LOCAL (statut de vérification indiqué pour chaque extrait) :
{extraits_doc}

{verites_terrain_pierre}
"""
                if mode in ("examens", "ipack", "textes"):
                    contexte_complet_ia = extraits_doc
                    if faits_champs.strip():
                        contexte_complet_ia += "\n\n" + mark_excerpt(faits_champs, title="Faits calculés par le programme", origin="program")
                    if verites_terrain_pierre.strip():
                        contexte_complet_ia += "\n\n" + mark_excerpt(verites_terrain_pierre, title="Retours d'assistance complémentaires")
                    if note_academie(academie_reponse):
                        contexte_complet_ia += "\n\n" + mark_excerpt(note_academie(academie_reponse),
                                                                     title="Académie de l'utilisateur", origin="program")

                consigne_ia = f"""Tu es l’assistant EPS destiné aux professionnels de l’éducation.
Tu réponds sur la pédagogie, les textes institutionnels et les procédures iPackEPS, Cyclades, Imag’in et Santorin à partir des documents fournis.

CONSIGNES DE RÉPONSE :
{Path("config/consignes_fiabilite.txt").read_text(encoding="utf-8")}

CONTEXTE DE LA DEMANDE :
Public sélectionné : {niveau_actuel_form}
Académie de l'utilisateur : {academie_reponse}
{note_academie(academie_reponse)}
Onglet : {contexte_choisi_nom}
{directive_onglet}
{bloc_video_consigne}

DOCUMENTS ET FAITS UTILES :
{contexte_complet_ia}

QUESTION :
{prompt}

CONTRÔLE FINAL DE LA RÉPONSE :
1. Réponds à l’opération et à l’état réellement décrits : une action inverse ou une étape déjà accomplie ne résout pas la demande. Attribue chaque étape au rôle qui possède le droit correspondant.
2. Restitue toutes les possibilités conditionnelles du passage applicable. Quand la décision dépend d’une appréciation, présente les branches et l’autorité de décision ; une note connue ou un nombre d’épreuves ne suffit pas à choisir une branche. Une contrainte logicielle appelle le circuit de résolution documenté, elle ne modifie pas le droit réglementaire.
3. Rattache chaque affirmation à la nature réelle de sa source : BO ou texte réglementaire, bulletin académique, guide logiciel. Pour une rubrique demandée mais non documentée, indique que les extraits ne fournissent pas ce niveau. Les titres et liens restent ceux des documents fournis, sans titre inventé ni attribution à un autre document.
4. La conclusion, les étapes et les réserves doivent donner la même décision. Garde seulement les démarches utiles au cas posé et les conditions établies par les sources.
Les titres, priorités et exemples des fiches facilitent la recherche ; vérifie l’applicabilité de leur contenu à la question actuelle.
"""

                try:
                    if mode in ("examens", "ipack", "textes"):
                        diagnostic_ia = {'question': prompt, 'public': niveau_actuel_form, 'version': _sha,
                                         'one_question_gpt41_test': _test_model == 'gpt-4.1',
                                         'test_model': _test_model,
                                         'albert_only_trial': _albert_only_trial,
                                         'mini_albert_trial': _mixed_trial,
                                         'albert_redige_trial': _albert_redige_trial,
                                         'faithful_sources_only': _faithful_trial,
                                         'test_api_call_limit': 2 if _test_model else None,
                                         'normalisation_question': normalise_question(prompt),
                                         'sources_recherche': sources_consultees,
                                         'recherche': fiches_diag, 'erreur_recherche': erreur_rag}
                        _orientation_llm = TracedLLM(_test_selector if _test_gpt41 else openai_direct.modele(
                            openai_api_key, max_tokens=600, timeout=20),
                            usage_ia, capture_text=False, stage='selection') if _orientation_active else None
                        if _faithful_trial:
                            reponse_ia = _generation_runtime.exact_source_answer.exact_answer(
                                _generation_llm, reviewer=_generation_runtime.documentary_review,
                                tracer=TracedLLM, question=prompt, public=niveau_actuel_form,
                                documents=contexte_complet_ia, audit=diagnostic_ia,
                                academy=academie_reponse, mode=mode, synthesis=True,
                                # Depuis le 25/12/2026 : gpt-6-luna choisit les passages, gpt-6.1-terra en secours.
                                selector_llm=(openai_direct.essai(_lot_moteur, openai_api_key)
                                    if (_gpt41_selection and _lot_moteur in getattr(openai_direct, "ESSAIS", {})) else
                                    openai_direct.modele(openai_api_key, max_tokens=600, timeout=30)
                                    if (_gpt41_selection or _mixed_trial or _albert_redige_trial) else None),
                                common_pool=not (_albert_redige_trial or _gpt41_selection))
                            usage_ia['calls'] = diagnostic_ia.get('calls', [])
                            _doc_utilises = set(diagnostic_ia.get('exact_extracts', {}).get('selected_ids', []))
                        else:
                            reponse_ia = review_exam_answer(
                                llm_reponse, question=prompt, public=niveau_actuel_form,
                                documents=contexte_complet_ia, audit=diagnostic_ia,
                                academy=academie_reponse, mode=mode,
                                selector_llm=_orientation_llm,
                                repair_enabled=not bool(_test_model) and not _albert_only_trial,
                                test_document_path=_single_target if _single_document_test else None,
                                test_short_prompt=_short_prompt_test,
                                selection_policy='gpt_shortlist' if _orientation_active else 'legacy',
                                instructions=Path("config/consignes_fiabilite.txt").read_text(encoding="utf-8"),
                            )
                            _doc_utilises = {e['document_id'] for c in diagnostic_ia['accepted_claims'] for e in c['evidence']}
                        sources_consultees = [(p['title'] + (' — ' + p['url'] if p['url'] else ''), None)
                                             for p in diagnostic_ia['documents'] if p['id'] in _doc_utilises]
                    else:
                        response = llm_reponse.complete(consigne_ia)
                        reponse_ia = response.text
                        if "ne dispose pas de la procédure exacte" in reponse_ia[:300] and "[FICHE PRIORITAIRE" in extraits_doc:
                            reponse_ia = llm_reponse.complete(consigne_ia + RELANCE_FICHE_PRIORITAIRE).text
                        reponse_ia = retirer_phrase_absence_apres_reponse(reponse_ia)
                    if mode in ("examens", "ipack", "textes"):
                        # Ne pas ajouter de prose après le contrôle : elle n'aurait aucune preuve associée.
                        texte_brut = reponse_ia
                    else:
                        texte_brut = complete_gt_shn_conditions(prompt, reponse_ia, extraits_doc)
                        texte_brut = constrain_santorin_unlock(prompt, texte_brut, extraits_doc)
                        texte_brut = prevent_invented_gt_medical_sequence(prompt, texte_brut, extraits_doc)
                    if verdict_champs:
                        texte_brut = (verdict_champs.replace("en duree", "en durée").replace("demi fond", "demi-fond")
                                      .replace("sauvetage (", "sauvetage aquatique (").replace("boxe (", "boxe française ("))
                except Exception as e:
                    if diagnostic_ia is not None:
                        diagnostic_ia['failure'] = type(e).__name__
                    if mode in ("examens", "ipack", "textes"):
                        diagnostic_ia = diagnostic_ia if diagnostic_ia is not None else {}
                        diagnostic_ia['failure'] = type(e).__name__
                        texte_brut = render_exam_fallback(
                            diagnostic_ia, question=prompt, documents=contexte_complet_ia,
                            academy=academie_reponse, mode=mode,
                        )
                        sources_consultees = [(p['title'] + (' — ' + p['url'] if p['url'] else ''), None)
                                             for p in diagnostic_ia.get('fallback_sources', [])]
                    else:
                        texte_brut = "Réponse non confirmée : veuillez renouveler votre demande."

        # ==================================================================
        # 7. MISE EN FORME FINALE, LOG ET AFFICHAGE
        # ✅ CORRECTION MAJEURE : ce bloc était auparavant DANS le "else" (cas non hors-sujet).
        # Résultat : la réponse "HORS PÉRIMÈTRE INSTITUTIONNEL" n'était jamais affichée
        # ni enregistrée dans le Google Sheet. Il est maintenant exécuté dans tous les cas.
        # ==================================================================

        if avertissement_academie_question:
            texte_brut = '<p>' + html_lib.escape(avertissement_academie_question) + '</p>' + texte_brut
        _onglet_suggere = suggested_tab(prompt, mode_initial)
        if _onglet_suggere:
            texte_brut = ('<p><strong>Cette question relève de l’onglet « ' + _onglet_suggere +
                          ' ».</strong> Pour vos prochaines questions sur ce sujet, choisissez cet onglet.</p>' + texte_brut)

        # ✅ L'IA entourait parfois le nom du tutoriel d'un lien inventé (https://example.com/...). On ne garde que le nom du fichier.
        texte_brut = re.sub(r"<a\s[^>]*>\s*([A-Za-z0-9_.-]+\.mp4)\s*</a>", r"\1", texte_brut, flags=re.IGNORECASE)

        # ✅ « Texte de référence » : on ne garde la ligne que si elle cite un vrai texte officiel (l'IA y mettait parfois
        # un titre de fiche ou une phrase). « Tutoriel associé » : on ne garde que les vrais fichiers .mp4 et adresses YouTube.
        def _garder_ligne(_l):
            if re.match(r"\s*(\*\*)?Texte de r[ée]f[ée]rence", _l, flags=re.IGNORECASE):
                return bool(re.search(r"d[ée]cret|circulaire|note de service|arr[êe]t[ée]|\bloi\b|code de|article [LRD]\b|bulletin officiel|\bB\.?O\.?\b|\bNOR\b", _l, flags=re.IGNORECASE)) and "SITUATION" not in _l
            if re.search(r"Tutoriel\s+(vid[ée]o\s+)?associ[ée]\s*:", _l, flags=re.IGNORECASE):
                if "http" in _l.lower():
                    # une adresse : seulement une vraie vidéo YouTube (identifiant de 11 caractères), jamais une adresse inventée
                    return bool(re.search(r"(youtu\.be/|youtube\.com/watch\?v=)[A-Za-z0-9_-]{11}(?![A-Za-z0-9_.-])", _l))
                return bool(re.search(r"\.mp4", _l, flags=re.IGNORECASE))
            return True
        # « [Titre de la vidéo](fichier.mp4) » écrit par l'IA : on ne garde que le nom du fichier, reconnu ensuite par le hub.
        texte_brut = re.sub(r"\[[^\]\n]*\]\(([A-Za-z0-9_.-]+\.mp4)\)", r"\1", str(texte_brut))
        texte_brut = "\n".join(_l for _l in str(texte_brut).split("\n") if _garder_ligne(_l))

        # 🧹 NETTOYAGE DES VIDÉOS POUR LE COLLÈGE (DNB)
        if est_college or est_dnb:
            texte_brut = re.sub(r"[a-zA-Z0-9_.-]+\.mp4", "", texte_brut, flags=re.IGNORECASE)

        # ✅ CORRECTION : le tuto ajouté dépend du sujet (avant : toujours « Evolution_et_fermeture_SSS »,
        # un fichier introuvable sur le site des tutoriels, et sans rapport avec un projet annuel ou un bilan)
        if est_sss:
            # ✅ CORRECTION : reconduction / fermeture d'abord (sinon « reconduction… comme pour l'ouverture » partait sur l'ouverture),
            # puis reprise de la saisie de l'an dernier = projet annuel ; à défaut, la vidéo de présentation des quatre modules.
            if any(w in p_low for w in ["reconduction", "reconduire", "fermeture", "fermer", "évolution", "evolution"]):
                video_sss = "Evolution_et_fermeture_SSS.mp4"
            elif any(w in p_low for w in ["projet", "année précédente", "annee precedente", "année dernière", "annee derniere", "an dernier", "importer", "récupérer", "recuperer"]):
                video_sss = "Projet_annuel_SSS.mp4"
            elif "bilan" in p_low:
                video_sss = "Bilan_annuel_SSS.mp4"
            elif "ouvr" in p_low:
                # ✅ CORRECTION : « nous voulons ouvrir une section » (sans le mot « ouverture ») recevait le tutoriel de fermeture
                video_sss = "Demande_ouverture_SSS.mp4"
            elif "groupe" in p_low:
                video_sss = "Gestion_groupes_iPackEPS.mp4"
            else:
                video_sss = "Configuration_modules_SSS.mp4"
            if not re.search(r"[A-Za-z0-9_]+_SSS\.mp4", texte_brut):
                texte_brut += "\n\n📺 Tutoriel associé : " + video_sss

        # ✅ CORRECTION : un sportif de haut niveau n'est pas une classe Sports-Études. Le tutoriel « classes Sports-Études »
        # n'est plus ajouté aux questions sur le haut niveau ; il reste réservé aux questions Sports-Études.
        if est_shn and not any(w in p_low for w in ["sport etude", "sport-etude", "sports-etudes", "sports etudes", "sport étude", "sport-étude", "sports-études", "sports études"]):
            texte_brut = re.sub(r"\n*📺\s*Tutoriel\s+associé\s*:\s*Configurer_Classes_Sports_Etudes\.mp4", "", texte_brut)

        texte_brut = texte_brut.replace("```html", "")
        texte_brut = texte_brut.replace("```HTML", "")
        texte_brut = texte_brut.replace("```", "")

        if mode == "textes" or est_dnb:
            texte_brut = re.sub(r"📺\s*Tutoriel\s+associé\s*:\s*.*", "", texte_brut, flags=re.IGNORECASE)

        texte_brut = re.sub(
            r"📺\s*Tutoriel\s+associé\s*:\s*(aucun|aucun\.?|none|non|\/|-|\s*)*$",
            "",
            texte_brut,
            flags=re.IGNORECASE | re.MULTILINE,
        )

        if mode == "textes" and diagnostic_ia is None:
            texte_brut = re.sub(
                r"("
                r"Articles?\s+[\dLRDABab\.\-\s,–]+"
                r"|Code\s+(?:de\s+l['\s]éducation|pénal|civil|du\s+sport|de\s+la\s+sécurité\s+sociale|du\s+travail)"
                r"|Loi\s+(?:n[°º]\s*)?[\d\-\/\w\sûûéàê]+"
                r"|Décret\s+(?:n[°º]\s*)?[\d\-\/\w\s]+"
                r"|Arrêté\s+(?:du\s+[\d\/\w\s]+|n[°º]\s*[\d\-\/\w\s]+)?"
                r"|Circulaire\s+(?:n[°º]\s*)?[\d\-\/\w\s]+"
                r"|\bB\.?O\.?\b\s*(?:n[°º]\s*)?[\d\-\/\w\s]+"
                r"|Bulletin\s+officiel"
                r"|RGPD"
                r")",
                r'<span class="law-highlight">\1</span>',
                texte_brut,
                flags=re.IGNORECASE
            )
            texte_brut = texte_brut.replace('<span class="law-highlight"><span class="law-highlight">', '<span class="law-highlight">').replace("</span></span>", "</span>")

        texte_brut = clean_video_placeholders(texte_brut)
        re_links = re.sub(
            r"\[([^\]]+)\]\((https?://[^\)]+)\)",
            r'<a href="\2" target="_blank" style="color: #FFB020 !important; text-decoration: underline;">\1</a>',
            texte_brut,
        )
        texte_brut = re_links

        # ✅ CORRECTION D'AFFICHAGE : le gras Markdown **texte** de l'IA devenait des astérisques visibles
        texte_brut = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", texte_brut, flags=re.DOTALL)
        # ✅ CORRECTION D'AFFICHAGE : un mot entre balises <code> apparaissait en pavé blanc illisible (ex. « DISP »),
        # et les accents graves `[Menu]` de l'IA restaient visibles. Les deux deviennent du gras.
        texte_brut = re.sub(r"<code>(.*?)</code>", r"<strong>\1</strong>", texte_brut, flags=re.DOTALL | re.IGNORECASE)
        texte_brut = re.sub(r"`([^`\n]+)`", r"<strong>\1</strong>", texte_brut)

        texte_nettoye = texte_brut.replace("\r\n", "\n").replace("\r", "\n")
        texte_final = (
            texte_nettoye.replace("<p>", "")
            .replace("</p>", "<br>")
        )
        # ✅ CORRECTION D'AFFICHAGE : les retours à la ligne situés entre les balises de liste
        # (<ol>, <ul>, <li>) devenaient des <br> placés dans la liste, que le navigateur affichait
        # comme des puces ou des numéros vides. On les retire avant la conversion en <br>.
        _balises_bloc = r"(?:ol|ul|li|h3|h4)"
        texte_final = re.sub(r"[ \t]*\n\s*(?=</?" + _balises_bloc + r"\b)", "", texte_final)
        texte_final = re.sub(r"(</?" + _balises_bloc + r"\b[^>]*>)[ \t]*\n\s*", r"\1", texte_final)
        texte_final = re.sub(r"\n{3,}", "\n\n", texte_final)
        texte_final = texte_final.replace("\n", "<br>")
        # Terme défini par les textes (« à titre exceptionnel », transport d'élèves) : surligné et défini sous la réponse.
        from termes_definis import mark_exceptionnel
        texte_final = mark_exceptionnel(texte_final, prompt)

        phrase_contexte = (
            f"<div style='font-size: 12.5px; color: #94A3B8; margin-bottom: 10px; border-bottom: 1px dashed rgba(255,255,255,0.1); padding-bottom: 5px;'>📍 <em>Contexte utilisé pour cette réponse : {contexte_choisi_nom} — Niveau : <b>{public_label(niveau_actuel_form)}</b>.</em></div>"
        )

        # Mention d'interface demandée : hors génération et hors preuves documentaires.
        footer_assistance = ""
        if mode in ("ipack", "examens"):
            footer_assistance = (
                "<div style='margin-top: 12px; font-size: 12px; color: #94A3B8;'>"
                "Je peux faire des erreurs. Mes concepteurs analysent mes réponses pour les améliorer ; "
                "en cas de doute, vous pouvez revenir poser votre question plus tard."
                "</div>"
            )

        # ✅ AJOUT : onglet Textes, on montre sur quels documents s'appuie la réponse
        bloc_sources = ""
        if sources_consultees and not (diagnostic_ia and diagnostic_ia.get("rendered_answer")):
            # On ne garde que les documents proches du meilleur résultat (évite d'afficher des sources peu pertinentes)
            scores = [sc for _, sc in sources_consultees if sc is not None]
            meilleur = max(scores) if scores else None
            vus = []
            for lib, sc in sources_consultees:
                if not lib or lib in vus:
                    continue
                if meilleur is not None and sc is not None and sc < 0.9 * meilleur:
                    continue
                vus.append(lib)
            if vus:
                bloc_sources = (
                    "<div style='margin-top: 14px; padding: 8px 10px; border-left: 3px solid #38BDF8; font-size: 12.5px; color: #CBD5E1;'>"
                    "<details><summary>Références institutionnelles</summary>"
                    + "<br>".join("• " + v for v in vus[:5])
                    + "</details></div>"
                )

        # 🔎 DIAGNOSTIC (MODE ADMIN UNIQUEMENT) : quelles fiches la recherche a transmises à l'IA pour cette question.
        # Sert à comprendre un « je ne dispose pas de la procédure » : fiche absente de la liste = problème de recherche ;
        # fiche présente = l'IA l'a reçue mais ne s'en est pas servie. Les collègues ne voient jamais ce bloc.
        bloc_diag = ""
        if st.session_state.get("is_admin", False) and origine_reponse == "ia":
            lignes_diag = [
                "• " + html_lib.escape(t) + (f" <em>({sc:.2f})</em>" if isinstance(sc, (int, float)) else "")
                for t, sc in fiches_diag
            ] or ["Aucune fiche transmise à l'IA."]
            if erreur_rag:
                lignes_diag.insert(0, "⚠️ Erreur pendant la recherche : " + html_lib.escape(erreur_rag))
            if reponse_en_dur_ecartee:
                lignes_diag.insert(0, "↪️ Réponse en dur écartée par l'arbitre : " + html_lib.escape(reponse_en_dur_ecartee) + "…")
            bloc_diag = (
                "<div style='margin-top: 14px; padding: 8px 10px; border-left: 3px solid #F59E0B; font-size: 12px; color: #CBD5E1;'>"
                "<details><summary>Diagnostic administrateur — fiches transmises</summary>" + "<br>".join(lignes_diag) + "</details></div>"
            )

        formatted_answer = (
            f'<div class="{color_card}">{phrase_contexte}<strong>{badge} :</strong><br>{texte_final}{bloc_sources}{footer_assistance}{bloc_diag}</div>'
        )

        # Finaliser le diagnostic avant l'envoi, pour tous les visiteurs.
        if diagnostic_ia is not None:
            diagnostic_ia['usage_response'] = usage_summary(usage_ia)
            diagnostic_ia['answer_after_controls'] = texte_brut
            diagnostic_ia['displayed_body'] = texte_final
            diagnostic_ia['sources_affichees_finales'] = sources_consultees
        _trace_fields = make_trace_payload(
            question=prompt, answer=texte_brut, mode=mode, public=niveau_actuel_form,
            academy=academie_reponse, version=_sha, origin=origine_reponse,
            diagnostic=diagnostic_ia, usage=usage_ia)
        # Même journal pour les questions des collègues et les rejeux administrateur.
        log_interaction(
            question=prompt, reponse=texte_brut, mode=mode,
            contexte=contexte_choisi_nom, niveau=niveau_actuel_form,
            usage=usage_summary(usage_ia) if mode in ("examens", "ipack", "textes") else None,
            academie=academie_reponse, version=_sha, trace_fields=_trace_fields)

        st.session_state.messages_hub.append(
            {"role": "assistant", "type": "text", "content": formatted_answer,
             "aide_reperage": (_guide_demande or offer_navigation_help(mode, niveau_actuel_form, origine_reponse, texte_brut)
                               or (mode == "ipack" and bool(suggested_entries(prompt, public_label(niveau_actuel_form))))),
             "guide_ouvert": _guide_demande,
             "mode_guide": "examens" if mode == "examens" else None,
             "extraits": extraits_doc if origine_reponse == "ia" and st.session_state.get("is_admin", False) else "",
             "diagnostic_ia": diagnostic_ia if st.session_state.get("is_admin", False) else None,
             "version": _sha,
             # Autres cas décrits par les fiches : proposés en boutons sous la réponse (au plus 2).
             "autres_cas": ((diagnostic_ia or {}).get('short_answer') or {}).get('autres_cas') if isinstance(diagnostic_ia, dict) else None,
             "question_origine": prompt,
             "usage_ia": usage_summary(usage_ia) if mode in ("examens", "ipack", "textes") else None}
        )

        _texte_medias = _generation_runtime.exact_source_answer.media_text(diagnostic_ia, texte_final)
        for video_name, video_url in VIDEOS_TUTOS.items():
            if video_name in _texte_medias:
                if est_dnb and "santorin" in video_name.lower():
                    continue
                st.session_state.messages_hub.append(
                    {"role": "assistant", "type": "video", "content": video_url}
                )

        # ✅ Les fiches rédigées d'après les vidéos donnent l'adresse de la vidéo (« - Vidéo : https://... ») et non un nom
        # de fichier .mp4 : sans ce bloc, la vidéo n'était plus affichée sous la réponse.
        if mode != "textes" and not est_dnb:
            _deja = {m["content"] for m in st.session_state.messages_hub if m.get("type") == "video"}
            for _url in re.findall(r"https?://(?:www\.)?(?:youtu\.be/|youtube\.com/watch\?v=)[A-Za-z0-9_-]{6,}", _texte_medias)[:1]:
                if _url not in _deja:
                    st.session_state.messages_hub.append(
                        {"role": "assistant", "type": "video", "content": _url}
                    )

        if mode in ("examens", "ipack"):
            _deja = {m["content"] for m in st.session_state.messages_hub if m.get("type") == "video"}
            for _url in supporting_tutorials(diagnostic_ia, catalog()):
                if _url not in _deja:
                    st.session_state.messages_hub.append({"role":"assistant", "type":"video", "content":_url})

        st.session_state.nb_reponses = st.session_state.get("nb_reponses", 0) + 1
        st.rerun()

if "messages_hub" in st.session_state and st.session_state.messages_hub:
    st.markdown('<div style="margin-top: 15px;">', unsafe_allow_html=True)
    # La question et la réponse, puis les tutoriels associés.
    _question_guide = ""
    for m in st.session_state.messages_hub:
        if m.get("type") == "video":
            continue
        if m.get("role") == "user":
            _question_guide = m.get("question_brute", "")
        with st.chat_message(m["role"]):
            st.markdown(m["content"], unsafe_allow_html=True)
            if m.get("usage_ia") is not None:
                _usage = m["usage_ia"]
                _qualif = "" if _usage['complete'] else " · relevé incomplet"
                if _usage.get('cache_hit'):
                    _qualif += " · réponse reprise du cache"
                if _usage.get('models'):
                    _qualif += " · modèle : " + ", ".join(_usage['models'])
                if _usage.get('fallback_used'):
                    _qualif += " · secours GPT utilisé"
                if m.get('version'):
                    _qualif += " · version " + m['version']
                _jetons = (f"{_usage['input_tokens']} jetons d'entrée · {_usage['output_tokens']} jetons de sortie"
                           if _usage['complete'] or _usage['calls_with_usage'] else "jetons indisponibles")
                _repartition = (f" · orientation : {_usage.get('selection_calls', 0)} · rédaction : {_usage.get('generation_calls', 0)}"
                                if _usage.get('selection_calls') else '')
                st.caption(f"Usage IA : {_usage['calls']} appels IA{_repartition} · "
                           f"{_jetons}"
                           f" · {_usage['duration_seconds']:.1f} s d'appels{_qualif} · hors recherche documentaire")
            if m.get("autres_cas") and m.get("question_origine"):
                st.markdown('<div style="margin-top:0.6rem;font-weight:600">Votre situation est différente ?</div>',
                            unsafe_allow_html=True)
                _cols_cas = st.columns(len(m["autres_cas"]))
                for _i, _cas in enumerate(m["autres_cas"]):
                    if _cols_cas[_i].button("➜ " + _cas, key="autre_cas_" + str(id(m)) + "_" + str(_i), use_container_width=True):
                        st.session_state.current_prompt = m["question_origine"] + " (situation : " + _cas + ")"
                        st.rerun()
            if m.get("aide_reperage"):
                from guided_navigation import render_guide
                with st.container(key="guide_callout_" + str(id(m))), st.expander("❓ Besoin d’aide ? Être guidé pas à pas — cliquez ici", expanded=m.get("guide_ouvert", False)) :
                    render_guide(st, "guide_" + str(id(m)), public_label(st.session_state.get("niveau_actif_form", "")),
                                 on_done=lambda m=m: m.update(aide_reperage=False, guide_ouvert=False),
                                 question=_question_guide, mode=m.get("mode_guide"))
            # Passages transmis à l'IA : diagnostic réservé au mode admin, les collègues ne voient que la réponse.
            if m.get("extraits") and st.session_state.get("is_admin", False):
                with st.expander("Documents et passages transmis pour cette réponse" + "\u200b" * (st.session_state.get("nb_reponses", 0) % 2)):
                    st.caption("Ces passages ont été fournis au modèle ; leur présence ne garantit pas que chaque phrase de sa réponse est justifiée.")
                    st.code(m["extraits"], language=None)
            if m.get("diagnostic_ia") and st.session_state.get("is_admin", False):
                try:
                    from admin_fiche_pilot_loader import load_panel
                    _render_fiche_pilot = load_panel().render
                    _render_fiche_pilot(st, m["diagnostic_ia"], "fiche_pilot_" + str(id(m)))
                except (OSError, ValueError, KeyError, AttributeError, TypeError):
                    st.warning("Contrôle pilote indisponible ; la réponse reste inchangée.")
                with st.expander("Trace exacte des appels IA et vérification des affirmations"):
                    st.caption("Le programme contrôle l'existence des passages et fixe les étiquettes de source. L'interprétation et l'applicabilité de la rédaction ne sont pas prouvées automatiquement. Cette trace est également transmise au journal privé pour analyse.")
                    st.download_button("Télécharger la trace de cette réponse", json.dumps(m["diagnostic_ia"], ensure_ascii=False, indent=2),
                                       file_name="trace_lecture_ia.json", mime="application/json", key="trace_ia_" + str(id(m)), on_click="ignore")
                    st.json(m["diagnostic_ia"])
    st.markdown("</div>", unsafe_allow_html=True)

    # Les tutoriels associés restent affichés après la réponse.
    for m in st.session_state.messages_hub:
        if m.get("type") == "video":
            with st.chat_message(m["role"]):
                st.video(m["content"])

    st.button("✍️ Poser une autre question", key="nouvelle_question",
              on_click=lambda: new_question(st.session_state))



# ======================================================================
# 10. MENTIONS LÉGALES (EN BAS DE PAGE, REPLIÉES PAR DÉFAUT)
# ======================================================================
# Placées après la réponse : sur téléphone, une notice ouverte ne repousse plus la réponse en bas de page.
# Le libellé change de façon invisible à chaque nouvelle réponse : Streamlit recrée alors l'encart,
# qui se referme, et seules la question et la réponse restent dépliées.
_suffixe_notice = "\u200b" * (st.session_state.get("nb_reponses", 0) % 2)
with st.container(key="notice_rgpd"), st.expander(
    "🔒 Mentions légales" + _suffixe_notice, expanded=False
):
    st.markdown("""
    <div style="margin-top:4px;padding:20px;background:rgba(15,23,42,0.94);border:1px solid #64748B;border-radius:10px;color:#E2E8F0;font-size:14px;line-height:1.65;">
    <h2 style="color:#FFFFFF;font-size:19px;">HUB IA EPS — Utilisation et protection des données</h2>
    <h3 style="color:#38BDF8;font-size:16px;">À quoi sert le HUB ?</h3>
    <p>Le HUB accompagne les professionnels de l’éducation dans leurs recherches pédagogiques, réglementaires et techniques, notamment concernant iPackEPS et les examens en EPS. Il s’appuie sur une base documentaire et sur l’intelligence artificielle. Ses réponses peuvent comporter des erreurs ou des informations incomplètes : vérifiez les textes officiels applicables et leur actualité avant toute décision. Le HUB ne remplace pas les autorités compétentes ni les procédures institutionnelles.</p>
    <h3 style="color:#38BDF8;font-size:16px;">Protégez les élèves et les autres personnes</h3>
    <p><strong>Ne saisissez aucun nom, prénom ni information permettant d’identifier un élève, une famille, un collègue ou toute autre personne.</strong> Vérifiez également les textes copiés-collés. Retirez les coordonnées, identifiants, numéros d’élève, photographies et signatures. Ne transmettez pas de certificats médicaux, de diagnostics individuels, de bulletins nominatifs ni de documents confidentiels. Décrivez uniquement les éléments nécessaires à votre question, par exemple « un élève de troisième ». Le retrait du nom ne suffit pas si les autres détails permettent de reconnaître la personne. À la validation du formulaire, le HUB recherche certains noms et coordonnées. Si le contrôle déclenche une alerte, corrigez votre question avant de la valider à nouveau. Ce contrôle peut laisser passer des informations identifiantes.</p>
    <h3 style="color:#38BDF8;font-size:16px;">Utilisation des échanges</h3>
    <p>Les questions et les extraits copiés sont traités pour rechercher les informations pertinentes et produire une réponse. Un journal Google Sheets enregistre la date et l’heure, la question, la réponse, le mode, le niveau et le contexte sélectionnés, ainsi qu’un identifiant aléatoire d’essai et une trace technique (fiches et passages transmis, rédaction, contrôles et consommation IA lorsqu’ils sont disponibles). Ces échanges permettent aux gestionnaires d’analyser les réponses, de repérer les erreurs et d’améliorer la fiabilité du HUB. Cet enregistrement ne constitue pas, à lui seul, un entraînement automatique des modèles d’intelligence artificielle.</p>
    <p>Le code du HUB n’ajoute à ce journal aucun identifiant de connexion, adresse IP ou adresse électronique de l’utilisateur. Le compteur affiche un total de sessions, sans identifier les visiteurs uniques.</p>
    <h3 style="color:#38BDF8;font-size:16px;">Accès et services utilisés</h3>
    <p>L’accès au journal est limité aux deux personnes chargées du SAV iPackEPS. Les services mobilisés sont Streamlit pour l’hébergement et l’exécution de l’application, OpenAI pour la recherche documentaire et la sélection des fiches, Albert API pour la rédaction des réponses (OpenAI en secours technique), et Google Apps Script et Google Sheets pour l’enregistrement des échanges. GitHub héberge le code et les ressources documentaires.</p>
    <h3 style="color:#38BDF8;font-size:16px;">Durée de conservation</h3>
    <p>Les échanges sont conservés uniquement pendant le temps nécessaire à leur analyse et à l’amélioration du HUB, dans la limite de six mois à compter de leur enregistrement. Ils sont supprimés manuellement lorsque leur analyse et les corrections correspondantes sont terminées, sans attendre cette échéance. Les enseignements utiles peuvent être conservés sous forme de fiches générales ne permettant pas d’identifier une personne. Cette durée concerne le journal du HUB ; les traitements et durées propres aux prestataires relèvent de leurs conditions applicables.</p>
    <h3 style="color:#38BDF8;font-size:16px;">Traitement hors de l’Union européenne</h3>
    <p>L’application est hébergée sur Streamlit Community Cloud aux États-Unis. Les questions passent donc par un hébergement situé hors de l’Union européenne. OpenAI et Google peuvent également traiter des données hors de l’Union européenne. Les plateformes peuvent traiter des données techniques pour leur fonctionnement et leur sécurité, indépendamment du journal du HUB.</p>
    <h3 style="color:#38BDF8;font-size:16px;">Responsable et exercice de vos droits</h3>
    <p>Les responsables du traitement sont M. Armant et M. Gilaber. Pour toute question relative à vos données, pour signaler un envoi involontaire d’informations personnelles ou pour exercer vos droits, contactez l’assistance du HUB IA EPS : <a href="mailto:hubiaeps@ac-aix-marseille.fr" style="color:#7DD3FC;">hubiaeps@ac-aix-marseille.fr</a>.</p>
    <p>Dans les conditions prévues par le RGPD, vous pouvez demander l’accès à vos données, leur rectification, leur effacement ou la limitation de leur traitement. Le droit d’opposition s’applique notamment lorsque le traitement repose sur l’intérêt légitime. Pour retrouver un échange, indiquez sa date approximative et son sujet, sans transmettre de nouvelles informations concernant un élève. Vous pouvez également déposer une réclamation auprès de la <a href="https://www.cnil.fr" target="_blank" rel="noopener noreferrer" style="color:#7DD3FC;">CNIL</a>.</p>
    <p style="color:#CBD5E1;font-size:12px;">Version du 11 octobre 2026. Les informations relatives à la base légale et aux garanties contractuelles des transferts internationaux sont en cours de finalisation. Cette notice ne constitue pas une certification de conformité RGPD.</p>
    </div>
    """, unsafe_allow_html=True)
