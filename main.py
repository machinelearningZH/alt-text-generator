from concurrent.futures import ThreadPoolExecutor, as_completed

import streamlit as st
from streamlit.runtime.uploaded_file_manager import UploadedFile

from _core.app_info import APP_INFO
from _core.config import config
from _core.exporter import ExcelExporter
from _core.image_upload import (
    ImagePixelLimitError,
    ImagePreparationError,
    MultiPageTiffError,
    PreparedImage,
    prepare_image,
)
from _core.llm_processing import AltTextGenerator
from _core.logger import get_logger
from _core.sample_urls import SAMPLE_URLS
from _core.web_scraper import WebScraper

st.set_page_config(
    page_title=config["app_name"],
    layout="wide",
    initial_sidebar_state="expanded",
)

logger = get_logger(__name__)


# Initialize session state
if "images" not in st.session_state:
    st.session_state.images = []
if "processed_url" not in st.session_state:
    st.session_state.processed_url = ""

# TODO: Find better name for this state variable
if "ai_generator" not in st.session_state:
    try:
        st.session_state.ai_generator = AltTextGenerator()
    except ValueError:
        st.error(
            "❌ API-Konfigurationsfehler. Prüfe den OpenRouter-API-Schlüssel und die Einstellungen."
        )
        st.stop()


def display_image_safely(image: str | bytes) -> None:
    """Display a preview when Streamlit can render the image."""
    try:
        st.image(image, width=config["ui"]["image_display_width"])
    except Exception:
        logger.exception("Could not show image preview")
        st.caption("Die Bildvorschau konnte nicht angezeigt werden.")


def regenerate_alt_text(image_index: int) -> None:
    """Regenerate alt text for a specific image."""
    if 0 <= image_index < len(st.session_state.images):
        image = st.session_state.images[image_index]

        with st.spinner(f"Erstelle neuen Alt-Text für Bild {image_index + 1}..."):
            new_alt_text = st.session_state.ai_generator.generate_alt_text(image)

            if new_alt_text:
                st.session_state.images[image_index].suggested_alt_text = new_alt_text
                st.success(f"✅ Neuer Alt-Text für Bild {image_index + 1} erstellt!")
                st.rerun()
            else:
                st.error(
                    f"❌ Fehler beim Erstellen des Alt-Texts für Bild {image_index + 1}"
                )


def process_uploaded_image(image: PreparedImage, context_text: str) -> None:
    """Process an uploaded image and generate alt text."""
    with st.spinner("Erstelle Alt-Text für das hochgeladene Bild..."):
        alt_text = st.session_state.ai_generator.generate_alt_text_for_image(
            image, context=context_text.strip()
        )
    if not alt_text:
        st.error("❌ Fehler beim Erstellen des Alt-Texts")
        return

    st.session_state.uploaded_alt_text = alt_text
    st.session_state.uploaded_alt_context = context_text.strip()
    st.rerun()


def get_uploaded_image(uploaded_file: UploadedFile | None) -> PreparedImage | None:
    """Prepare the current upload and clear drafts from previous files."""
    upload_id = uploaded_file.file_id if uploaded_file is not None else None
    if st.session_state.get("upload_id") != upload_id:
        st.session_state.upload_id = upload_id
        st.session_state.pop("prepared_upload", None)
        st.session_state.pop("uploaded_alt_text", None)
        st.session_state.pop("uploaded_alt_context", None)
    if uploaded_file is None:
        return None
    if "prepared_upload" in st.session_state:
        return st.session_state.prepared_upload
    if uploaded_file.size > config["images"]["max_download_bytes"]:
        st.error("❌ Das Bild überschreitet die maximale Dateigrösse.")
        return None
    if uploaded_file.size == 0:
        st.error("❌ Die hochgeladene Datei ist leer.")
        return None
    try:
        image = prepare_image(uploaded_file.getvalue())
    except MultiPageTiffError:
        st.error(
            "❌ Mehrseitige TIFF-Dateien werden nicht unterstützt. Lade eine einzelne Seite hoch."
        )
        return None
    except ImagePixelLimitError:
        st.error("❌ Das Bild überschreitet die zulässige Pixelanzahl.")
        return None
    except ImagePreparationError:
        logger.warning("Could not prepare uploaded image", exc_info=True)
        st.error("❌ Die Datei konnte nicht als unterstütztes Bild gelesen werden.")
        return None
    st.session_state.prepared_upload = image
    return image


def process_url(url: str) -> None:
    """Extract images from a page and generate drafts for up to the configured limit."""
    st.session_state.images = []
    st.session_state.processed_url = ""
    st.session_state.pop("images_found", None)

    progress_bar = st.progress(20)
    status_text = st.empty()
    status_text.text("📄 Analysiere Webseite...")
    try:
        images = WebScraper().scrape_page(url)
        if images is None:
            st.error(
                "❌ URL ist nicht gültig, erreichbar oder gibt keinen HTML-Inhalt zurück."
            )
            return
        if not images:
            st.warning("⚠️ Keine unterstützten Bilder auf der Webseite gefunden.")
            return

        images_found = len(images)
        images = images[: config["ui"]["max_page_images"]]
        total_images = len(images)
        status_text.text("Erstelle Alt-Texte...")
        generate = st.session_state.ai_generator.generate_alt_text

        with ThreadPoolExecutor(max_workers=config["llm"]["max_workers"]) as executor:
            future_to_image = {
                executor.submit(generate, image): image for image in images
            }
            for completed, future in enumerate(as_completed(future_to_image), start=1):
                progress_bar.progress(20 + 80 * completed // total_images)
                status_text.text(
                    f"Erstelle Alt-Text für Bild {completed}/{total_images}..."
                )
                try:
                    future_to_image[future].suggested_alt_text = future.result() or ""
                except Exception:
                    logger.exception("Unexpected failure generating alt text")

        st.session_state.images = images
        st.session_state.processed_url = url
        st.session_state.images_found = images_found

        generated = sum(bool(image.suggested_alt_text) for image in images)
        if generated == total_images:
            st.success(f"✅ {generated} von {total_images} Alt-Texten erstellt.")
        elif generated:
            st.warning(f"⚠️ {generated} von {total_images} Alt-Texten erstellt.")
        else:
            st.error(
                f"❌ Für keines der {total_images} analysierten Bilder wurde ein Alt-Text erstellt."
            )
    finally:
        progress_bar.empty()
        status_text.empty()


def main() -> None:
    """Main application function."""
    with st.sidebar:
        st.header(f"✍️ {config['app_name']}")
        st.markdown(APP_INFO)

    # Create tabs
    tab1, tab2 = st.tabs(["🌐 Website analysieren", "📁 Bild hochladen"])

    with tab1:
        st.markdown("### Website-Analyse")

        selected_sample = st.selectbox(
            "🔗 Beispiel-URL auswählen...",
            SAMPLE_URLS,
            help="Wähle eine vordefinierte URL zum Testen",
        )

        # Set default value based on sample selection
        default_url = "" if selected_sample == SAMPLE_URLS[0] else selected_sample

        url = st.text_input(
            "➡️ oder hier eine eigene URL eingeben...",
            value=default_url,
            placeholder="https://zh.ch",
            help="Gib die vollständige URL einer öffentlichen Webseite ein",
        )

        # Process button
        if st.button("🔍 Webseite analysieren", type="primary"):
            if url.strip():
                process_url(url.strip())
            else:
                st.error("Bitte gib eine URL ein.")

        # Display results for website analysis
        if st.session_state.images:
            images = st.session_state.images
            analyzed = len(images)
            generated = sum(bool(image.suggested_alt_text) for image in images)
            images_found = st.session_state.get("images_found", analyzed)
            st.link_button(
                "Analysierte Webseite öffnen", st.session_state.processed_url
            )
            st.markdown(
                f"**Erstellt:** {generated} | **Fehlgeschlagen:** {analyzed - generated}"
            )
            if images_found > analyzed:
                st.warning(
                    f"{images_found} Bilder gefunden. Die ersten {analyzed} wurden analysiert."
                )

            exporter = ExcelExporter()
            try:
                with exporter.create_file(images) as excel_data:
                    st.download_button(
                        label="📊 Als Excel exportieren",
                        data=excel_data.getvalue(),
                        file_name=exporter.get_filename(),
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
            except (OSError, TypeError, ValueError):
                logger.exception("Could not create the Excel download")
                st.error("❌ Der Excel-Export konnte nicht erstellt werden.")

            st.divider()

            # Display each image
            for i, image in enumerate(st.session_state.images):
                with st.container():
                    col1, col2 = st.columns([1, 2])

                    with col1:
                        st.markdown(f"### Bild {i + 1}")
                        display_image_safely(image.url)

                        # Regenerate button
                        if st.button("🔄 Neu erstellen", key=f"regen_{i}"):
                            regenerate_alt_text(i)

                    with col2:
                        st.link_button("Bild-URL auf Webseite öffnen", image.url)

                        st.markdown("**Aktueller Alt-Text:**")
                        if image.alt_text:
                            st.info(image.alt_text)
                        elif image.alt_text == "":
                            st.warning(
                                'Leeres alt-Attribut (alt=""). Prüfe, ob das Bild dekorativ ist.'
                            )
                        else:
                            st.warning("Kein Alt-Text vorhanden (alt-Attribut fehlt)")

                        st.markdown("**KI-generierter Alt-Text (Deutsch):**")
                        if image.suggested_alt_text:
                            st.success(image.suggested_alt_text)
                        else:
                            st.error("Fehler beim Erstellen des Alt-Texts")

                        if image.context:
                            with st.expander("📝 Kontext der Webseite"):
                                st.text(
                                    image.context[: config["ui"]["max_context_display"]]
                                    + "..."
                                    if len(image.context)
                                    > config["ui"]["max_context_display"]
                                    else image.context
                                )

                    st.divider()

    with tab2:
        st.markdown("### Einzelnes Bild hochladen")

        # File upload
        uploaded_file = st.file_uploader(
            "📁 Bild auswählen",
            type=["png", "jpg", "jpeg", "webp", "tif", "tiff"],
            help="Unterstützte Formate: PNG, JPEG, WebP und einseitiges TIFF",
        )

        # Optional context input
        context_text = st.text_area(
            "📝 Kontext (optional)",
            placeholder=(
                "Beschreibe den Kontext des Bildes, "
                "z.B. wo es verwendet wird oder was es zeigt..."
            ),
            help="Zusätzlicher Kontext hilft bei der Erstellung besserer Alt-Texte",
            height=100,
        )

        # Process uploaded image
        prepared_image = get_uploaded_image(uploaded_file)
        if prepared_image is not None:
            col1, col2 = st.columns([1, 2])

            with col1:
                st.markdown("### Hochgeladenes Bild")
                display_image_safely(prepared_image.content)

                # Generate button
                if st.button(
                    "🤖 Alt-Text erstellen", type="primary", key="generate_upload"
                ):
                    process_uploaded_image(prepared_image, context_text)

            with col2:
                st.markdown("### Ergebnis")

                if st.session_state.get("uploaded_alt_text"):
                    used_context = st.session_state.get("uploaded_alt_context", "")
                    if context_text.strip() != used_context:
                        st.info(
                            "Der Kontext wurde geändert. Mit «Neu erstellen» "
                            "kann der Entwurf aktualisiert werden."
                        )
                    st.markdown("**KI-generierter Alt-Text (Deutsch):**")
                    st.success(st.session_state.uploaded_alt_text)

                    # Option to regenerate
                    if st.button("🔄 Neu erstellen", key="regen_upload"):
                        process_uploaded_image(prepared_image, context_text)

                    if used_context:
                        with st.expander("📝 Verwendeter Kontext"):
                            st.text(used_context)


if __name__ == "__main__":
    main()
