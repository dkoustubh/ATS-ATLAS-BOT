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

async def upload_file_to_nas(file_bytes: bytes, filename: str, dept: str, emp: str, proj: str, file_type: str) -> str:
    """
    Logs in to Synology NAS, creates the directory hierarchy:
      /ATS ATLAS BOT/<dept>/<emp>/<proj>/<file_type>
    and uploads the file content.
    Returns the file path on the NAS.
    """
    base_url = await get_reachable_nas_url()
    if not base_url:
        raise ConnectionError("Synology NAS is not reachable on LAN or WAN endpoints.")

    # Clean characters that might break path names
    def clean_name(name):
        return "".join(c for c in name if c.isalnum() or c in "._- ").strip()

    clean_dept = clean_name(dept)
    clean_emp = clean_name(emp)
    clean_proj = clean_name(proj)
    clean_type = clean_name(file_type)

    async with httpx.AsyncClient(verify=False, timeout=60.0) as client:
        # 1. Login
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
            # 2. Create Destination Folder
            # We want to create: /ATS ATLAS BOT/clean_dept/clean_emp/clean_proj/clean_type
            # By creating the leaf directory with force_parent=true, Synology FileStation will
            # automatically create all intermediate parent directories.
            parent_path = f"/ATS ATLAS BOT/{clean_dept}/{clean_emp}/{clean_proj}"
            create_folder_url = (
                f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.CreateFolder&version=2"
                f"&method=create&folder_path=\"{parent_path}\"&name=\"{clean_type}\""
                f"&force_parent=true&_sid={sid}"
            )
            r = await client.get(create_folder_url)
            create_res = r.json()
            if not create_res.get("success"):
                logger.warning(f"Folder creation status (it might already exist): {create_res}")

            # 3. Upload File
            dest_folder = f"{parent_path}/{clean_type}"
            upload_url = f"{base_url}/webapi/entry.cgi?api=SYNO.FileStation.Upload&version=2&method=upload&_sid={sid}"
            
            files = {
                'file': (filename, file_bytes, 'application/octet-stream')
            }
            data_fields = {
                'path': dest_folder,
                'overwrite': 'true',
                'create_parents': 'true'
            }
            
            r = await client.post(upload_url, data=data_fields, files=files)
            upload_res = r.json()
            
            if not upload_res.get("success"):
                raise IOError(f"NAS upload failed: {upload_res}")
            
            nas_file_path = f"{dest_folder}/{filename}"
            logger.info(f"File successfully uploaded to NAS: {nas_file_path}")
            return nas_file_path

        finally:
            # 4. Logout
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
