from models.types import MeetingNote


GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
GOOGLE_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
EXPORTABLE_MIMES = {GOOGLE_DOC_MIME}
READABLE_MIMES = {
    "text/plain",
    "text/markdown",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def fetch_notes_from_folder(service, folder_id: str) -> list[MeetingNote]:
    """Fetch all meeting notes from a Google Drive folder (including subfolders)."""
    notes = []
    _fetch_recursive(service, folder_id, notes)
    return notes


def _fetch_recursive(service, folder_id: str, notes: list[MeetingNote]) -> None:
    """Recursively fetch notes from a folder and its subfolders."""
    page_token = None
    query = f"'{folder_id}' in parents and trashed=false"

    while True:
        results = service.files().list(
            q=query,
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType)",
            pageToken=page_token,
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
        ).execute()

        for file_info in results.get("files", []):
            file_id = file_info["id"]
            file_name = file_info["name"]
            mime_type = file_info["mimeType"]

            # Recurse into subfolders
            if mime_type == "application/vnd.google-apps.folder":
                _fetch_recursive(service, file_id, notes)
                continue

            content = _read_file_content(service, file_id, file_name, mime_type)
            if content is not None:
                notes.append(MeetingNote(
                    file_id=file_id,
                    file_name=file_name,
                    content=content,
                ))
            else:
                print(f"  Skipped: {file_name} (type: {mime_type})")

        page_token = results.get("nextPageToken")
        if not page_token:
            break


def _read_file_content(service, file_id: str, file_name: str, mime_type: str) -> str | None:
    """Read file content based on MIME type."""
    try:
        if mime_type in EXPORTABLE_MIMES:
            content = service.files().export(
                fileId=file_id, mimeType="text/plain"
            ).execute()
            if isinstance(content, bytes):
                return content.decode("utf-8")
            return content

        if mime_type in READABLE_MIMES:
            content = service.files().get_media(fileId=file_id).execute()
            if isinstance(content, bytes):
                return content.decode("utf-8", errors="replace")
            return content

    except Exception as e:
        print(f"  Warning: Could not read '{file_name}' ({file_id}): {e}")

    return None
