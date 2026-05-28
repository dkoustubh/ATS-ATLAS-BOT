import httpx
import os
import logging
from app.config import settings

logger = logging.getLogger(__name__)

async def get_reachable_nas_url():
    """
    Probes the LAN and WAN URLs of the Synology NAS to find which one is reachable.
    """
    urls = [
        settings.nas_lan_url,
        settings.nas_wan_url
    ]
    
    # We use a short timeout for probing to avoid blocking
    async with httpx.AsyncClient(verify=False, timeout=2.0) as client:
        for url in urls:
            try:
                # Query the Info API to check connectivity
                info_url = f"{url}/webapi/query.cgi?api=SYNO.API.Info&version=1&method=query&query=SYNO.API.Auth,SYNO.FileStation.Upload,SYNO.FileStation.CreateFolder"
                r = await client.get(info_url)
                if r.status_code == 200:
                    logger.info(f"Connected to NAS at: {url}")
                    return url
            except Exception as e:
                logger.warning(f"Failed to reach NAS at {url}: {e}")
    return None

async def _nas_upload_file(client: httpx.AsyncClient, base_url: str, sid: str, parent_path: str, folder_name: str, filename: str, file_bytes: bytes) -> str:
    """Upload a file to a NAS folder within an existing session. Returns the full NAS path."""
    create_url = (
        f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2"
        f"&method=create&folder_path=\"{parent_path}\"&name=\"{folder_name}\""
        f"&force_parent=true&_sid={sid}"
    )
    r = await client.get(create_url)
    if not r.json().get("success"):
        logger.debug(f"Folder creation status (might already exist): {r.json()}")

    dest_folder = f"{parent_path}/{folder_name}"
    upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"

    files = {'file': (filename, file_bytes, 'application/octet-stream')}
    data_fields = {'path': dest_folder, 'overwrite': 'true', 'create_parents': 'true'}

    r = await client.post(upload_url, data=data_fields, files=files)
    if not r.json().get("success"):
        raise IOError(f"NAS upload failed: {r.json()}")

    nas_path = f"{dest_folder}/{filename}"
    logger.info(f"Uploaded to NAS: {nas_path}")
    return nas_path


async def upload_file_to_nas(file_bytes: bytes, filename: str, dept: str, emp: str, proj_code: str, proj_name: str) -> str:
    """
    Logs in to Synology NAS, creates the directory hierarchy:
      /ATS ATLAS BOT/Files/<dept>/<emp>/<proj_code>_<proj_name>/<filename>
    and uploads the file content. Also copies a copy to:
      /ATS ATLAS BOT/Files/<dept>/<emp>/<filename>
    Returns the primary (project-based) file path on the NAS.
    """
    base_url = await get_reachable_nas_url()
    if not base_url:
        raise ConnectionError("Synology NAS is not reachable on LAN or WAN endpoints.")

    def clean_name(name):
        return "".join(c for c in name if c.isalnum() or c in "._- ").strip()

    clean_dept = clean_name(dept)
    clean_emp = clean_name(emp)
    proj_folder = f"{clean_name(proj_code)}_{clean_name(proj_name)}"

    async with httpx.AsyncClient(verify=False, timeout=60.0) as client:
        login_url = (
            f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3"
            f"&method=login&account={settings.nas_username}&passwd={settings.nas_password}"
            f"&format=cookie&session=FileStation"
        )
        r = await client.get(login_url)
        login_res = r.json()
        if not login_res.get("success"):
            raise PermissionError(f"NAS login failed: {login_res}")

        sid = login_res["data"]["sid"]
        logger.info("NAS login successful.")

        try:
            # Primary upload: /ATS ATLAS BOT/Files/<dept>/<emp>/<proj_code>_<proj_name>/<filename>
            proj_parent = f"/ATS ATLAS BOT/Files/{clean_dept}/{clean_emp}"
            primary_path = await _nas_upload_file(client, base_url, sid, proj_parent, proj_folder, filename, file_bytes)

            # Employee copy: /ATS ATLAS BOT/Files/<dept>/<emp>/<filename>
            emp_folder = f"/ATS ATLAS BOT/Files/{clean_dept}/{clean_emp}"
            create_url = (
                f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2"
                f"&method=create&folder_path=\"{'/ATS ATLAS BOT/Files/' + clean_dept}\"&name=\"{clean_emp}\""
                f"&force_parent=true&_sid={sid}"
            )
            await client.get(create_url)
            upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"
            files = {'file': (filename, file_bytes, 'application/octet-stream')}
            data_fields = {'path': emp_folder, 'overwrite': 'true', 'create_parents': 'true'}
            await client.post(upload_url, data=data_fields, files=files)
            logger.info(f"Also saved employee copy to: {emp_folder}/{filename}")

            return primary_path

        finally:
            logout_url = f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}"
            try:
                await client.get(logout_url)
            except Exception:
                pass

async def sync_file_to_nas(local_path: str, nas_dest_folder: str, filename: str = None):
    """
    Generic helper to upload any local file to a specific NAS folder.
    Creates the destination folder with force_parent=true if it doesn't exist.
    Used for syncing Agent profiles, interactions, and feedback files.
    """
    if not os.path.exists(local_path):
        logger.warning(f"sync_file_to_nas: Local file not found: {local_path}")
        return

    base_url = await get_reachable_nas_url()
    if not base_url:
        logger.warning("NAS not reachable. Agent file sync skipped.")
        return

    if not filename:
        filename = os.path.basename(local_path)

    try:
        with open(local_path, "rb") as f:
            file_bytes = f.read()
    except Exception as e:
        logger.error(f"Failed to read local file for NAS sync: {e}")
        return

    async with httpx.AsyncClient(verify=False, timeout=30.0) as client:
        try:
            # 1. Login
            login_url = (
                f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3"
                f"&method=login&account={settings.nas_username}&passwd={settings.nas_password}"
                f"&format=cookie&session=FileStation"
            )
            r = await client.get(login_url)
            login_res = r.json()
            if not login_res.get("success"):
                logger.error(f"NAS login failed for agent sync: {login_res}")
                return

            sid = login_res["data"]["sid"]

            try:
                # 2. Create destination folder (force_parent creates intermediates)
                parent = "/".join(nas_dest_folder.rsplit("/", 1)[:-1]) or nas_dest_folder
                leaf = nas_dest_folder.rsplit("/", 1)[-1] if "/" in nas_dest_folder else nas_dest_folder
                create_url = (
                    f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2"
                    f"&method=create&folder_path=\"{parent}\"&name=\"{leaf}\""
                    f"&force_parent=true&_sid={sid}"
                )
                await client.get(create_url)

                # 3. Upload file
                upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"
                files = {'file': (filename, file_bytes, 'application/json')}
                data_fields = {
                    'path': nas_dest_folder,
                    'overwrite': 'true',
                    'create_parents': 'true'
                }
                r = await client.post(upload_url, data=data_fields, files=files)
                upload_res = r.json()

                if not upload_res.get("success"):
                    logger.error(f"NAS agent file upload failed: {upload_res}")
                else:
                    logger.info(f"Synced agent file to NAS: {nas_dest_folder}/{filename}")

            finally:
                logout_url = f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}"
                try:
                    await client.get(logout_url)
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Exception during agent NAS sync: {e}")

async def upload_structured_data_to_nas(
    raw_text: str,
    structured_json: dict,
    filename: str,
    project_code: str,
    project_name: str,
) -> dict:
    """
    Uploads structured document data to /ATS ATLAS BOT/Data/<ProjCode_ProjName>/ on the NAS.

    Uploads two files:
      - <filename>_raw.txt     (full extracted text)
      - <filename>_structured.json (Qwen-extracted structured JSON)

    Returns dict with keys: raw_text_path, json_path, data_folder
    """
    import json

    def clean_name(name):
        return "".join(c for c in name if c.isalnum() or c in "._- ").strip()

    proj_folder = f"{clean_name(project_code)}_{clean_name(project_name)}"
    base_path = f"/ATS ATLAS BOT/Data/{proj_folder}"

    base_url = await get_reachable_nas_url()
    if not base_url:
        raise ConnectionError("Synology NAS is not reachable.")

    raw_bytes = raw_text.encode("utf-8")
    json_bytes = json.dumps(structured_json, indent=2, default=str).encode("utf-8")

    raw_filename = f"{clean_name(filename)}_raw.txt"
    json_filename = f"{clean_name(filename)}_structured.json"

    async with httpx.AsyncClient(verify=False, timeout=60.0) as client:
        login_url = (
            f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3"
            f"&method=login&account={settings.nas_username}&passwd={settings.nas_password}"
            f"&format=cookie&session=FileStation"
        )
        r = await client.get(login_url)
        login_res = r.json()
        if not login_res.get("success"):
            raise PermissionError(f"NAS login failed: {login_res}")

        sid = login_res["data"]["sid"]

        try:
            create_folder_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2&method=create&_sid={sid}"

            async def _ensure_folder(parent_path, folder_name):
                """Create folder if it doesn't exist; swallow error if already exists."""
                r = await client.get(
                    f"{create_folder_url}&folder_path=\"{parent_path}\"&name=\"{folder_name}\""
                )
                result = r.json()
                if not result.get("success"):
                    err = result.get("error", {})
                    code = err.get("code", 0)
                    # code 1100 = folder already exists, that's fine
                    if code != 1100:
                        logger.warning(f"NAS mkdir {folder_name} under {parent_path}: {result}")

            await _ensure_folder("/ATS ATLAS BOT", "Data")
            await _ensure_folder("/ATS ATLAS BOT/Data", proj_folder)

            upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"

            async def _upload_file(nas_filename: str, file_bytes: bytes, content_type: str):
                files = {"file": (nas_filename, file_bytes, content_type)}
                data_fields = {"path": base_path, "overwrite": "true", "create_parents": "true"}
                r = await client.post(upload_url, data=data_fields, files=files)
                if not r.json().get("success"):
                    logger.error(f"NAS upload {nas_filename} failed: {r.json()}")

            raw_path = f"{base_path}/{raw_filename}"
            json_path = f"{base_path}/{json_filename}"

            await _upload_file(raw_filename, raw_bytes, "text/plain")
            await _upload_file(json_filename, json_bytes, "application/json")

            logger.info(f"Structured data uploaded to NAS: {base_path}")
            return {
                "data_folder": base_path,
                "raw_text_path": raw_path,
                "json_path": json_path,
            }

        finally:
            logout_url = f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}"
            try:
                await client.get(logout_url)
            except Exception:
                pass


async def _nas_login(base_url: str = None) -> tuple[str, str, httpx.AsyncClient] | tuple[None, None, None]:
    """Log in to NAS and return (base_url, sid, client). Returns (None, None, None) on failure."""
    try:
        if not base_url:
            base_url = await get_reachable_nas_url()
        if not base_url:
            return None, None, None
        client = httpx.AsyncClient(verify=False, timeout=30.0)
        login_url = (
            f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3"
            f"&method=login&account={settings.nas_username}&passwd={settings.nas_password}"
            f"&format=cookie&session=FileStation"
        )
        r = await client.get(login_url)
        res = r.json()
        if not res.get("success"):
            await client.aclose()
            return None, None, None
        return base_url, res["data"]["sid"], client
    except Exception as e:
        logger.warning(f"NAS login failed: {e}")
        return None, None, None


async def nas_list_files(folder_path: str) -> list[dict]:
    """List files and folders in a NAS directory using SYNO.FileStation.List."""
    base_url, sid, client = await _nas_login()
    if not base_url:
        logger.warning("NAS not reachable, cannot list files.")
        return []

    try:
        list_url = (
            f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.List&version=2"
            f"&method=list&folder_path=\"{folder_path}\""
            f"&filetype=all&sort_by=name&sort_direction=asc"
            f"&additional=real_path,size&_sid={sid}"
        )
        r = await client.get(list_url)
        res = r.json()
        if res.get("success"):
            return res.get("data", {}).get("files", [])
        logger.warning(f"NAS list failed: {res}")
        return []
    except Exception as e:
        logger.warning(f"NAS list error: {e}")
        return []
    finally:
        try:
            await client.get(f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}")
        except Exception:
            pass
        await client.aclose()


async def nas_download_file(file_path: str) -> str | None:
    """Download a file from NAS using SYNO.FileStation.Download. Returns text content or None."""
    base_url, sid, client = await _nas_login()
    if not base_url:
        return None

    try:
        download_url = (
            f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Download&version=2"
            f"&method=download&path=\"{file_path}\"&mode=open&_sid={sid}"
        )
        r = await client.get(download_url)
        if r.status_code == 200 and len(r.text) > 0:
            return r.text
        logger.warning(f"NAS download failed for {file_path}: HTTP {r.status_code}")
        return None
    except Exception as e:
        logger.warning(f"NAS download error for {file_path}: {e}")
        return None
    finally:
        try:
            await client.get(f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}")
        except Exception:
            pass
        await client.aclose()


async def search_raw_texts_on_nas(keywords: list[str]) -> list[dict]:
    """Search all _raw.txt files under /ATS ATLAS BOT/Data/ for keywords.
    Returns list of {filename, project, snippet} for each match."""
    results = []

    # List top-level project folders under /ATS ATLAS BOT/Data/
    entries = await nas_list_files("/ATS ATLAS BOT/Data")
    if not entries:
        return results

    project_folders = [e for e in entries if e.get("isdir")]
    logger.info(f"Found {len(project_folders)} project folders on NAS under Data/")

    for proj in project_folders:
        proj_path = proj.get("path", "")
        if not proj_path:
            continue

        # List files in project folder
        files = await nas_list_files(proj_path)
        raw_files = [f for f in files if f.get("name", "").endswith("_raw.txt")]

        for rf in raw_files:
            raw_path = rf.get("path", "")
            name = rf.get("name", "unknown")
            content = await nas_download_file(raw_path)
            if not content:
                continue

            # Search for keywords in the raw text
            content_lower = content.lower()
            matched_kw = [kw for kw in keywords if kw in content_lower]
            if not matched_kw:
                continue

            # Extract a snippet around first keyword match
            first_kw = matched_kw[0]
            idx = content_lower.find(first_kw)
            start = max(0, idx - 200)
            end = min(len(content), idx + 500)
            snippet = content[start:end]

            # Include the project folder name for context
            proj_name = proj.get("name", proj_path.rsplit("/", 1)[-1])

            results.append({
                "filename": name,
                "project": proj_name,
                "project_path": proj_path,
                "matched_keywords": list(matched_kw),
                "snippet": snippet,
            })

    return results


async def upload_metadata_sidecar(file_bytes: bytes, original_filename: str, dept: str, emp_name: str, proj_name: str, file_type: str) -> str:
    """
    Uploads a .metadata.json sidecar file next to the original document on the NAS.
    """
    base_url = await get_reachable_nas_url()
    if not base_url:
        raise ConnectionError("Synology NAS is not reachable.")

    def clean_name(name):
        return "".join(c for c in name if c.isalnum() or c in "._- ").strip()

    clean_dept = clean_name(dept)
    clean_emp = clean_name(emp_name)
    clean_proj = clean_name(proj_name)
    clean_type = clean_name(file_type)
    
    metadata_filename = f"{original_filename}.metadata.json"
    dest_folder = f"/ATS ATLAS BOT/Files/{clean_dept}/{clean_emp}/{clean_proj}/{clean_type}"

    async with httpx.AsyncClient(verify=False, timeout=30.0) as client:
        login_url = (
            f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3"
            f"&method=login&account={settings.nas_username}&passwd={settings.nas_password}"
            f"&format=cookie&session=FileStation"
        )
        r = await client.get(login_url)
        sid = r.json()["data"]["sid"]

        try:
            upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"
            files = {'file': (metadata_filename, file_bytes, 'application/json')}
            data_fields = {
                'path': dest_folder,
                'overwrite': 'true',
                'create_parents': 'true'
            }
            r = await client.post(upload_url, data=data_fields, files=files)
            if not r.json().get("success"):
                logger.error(f"Metadata sidecar upload failed: {r.text}")
                return None
            
            return f"{dest_folder}/{metadata_filename}"
        finally:
            await client.get(f"{base_url}/webapi/auth.cgi?api=SYNO.API.Auth&version=3&method=logout&_sid={sid}")
