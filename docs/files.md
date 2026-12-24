# Files and storage

Open **Files** to see how much space your Library has left. **Drives** shows the server location, volumes, partition details where available and the last reported disk health. A missing reading means Harbor cannot tell you the drive’s condition.

## Find and organize

- Select a folder and choose **Open folder**. Use the folder names above the toolbar to jump back up.
- **Search** in the Files toolbar includes subfolders. Tap the search term to clear it. The search in the top bar looks across Harbor.
- Sort by name, newest first or largest first. Folder sizes are excluded from the size comparison.
- For **Move or rename**, choose the destination folder, edit the name if needed and check the full path before confirming.
- **Create ZIP** puts a copy beside the original. It needs room on the same drive.

## Upload and recover

Choose **Upload** inside the destination folder. Keep this tab open. You can switch to **Activity** to follow the upload. The server accepts one file per request with a 1 GiB limit including form data. An interrupted transfer cannot resume. Check the destination before you retry.

If a name is already taken, choose a different name or enable **Save previous version**. Harbor needs space for both the incoming file and a copy of the existing one. Under **Versions**, select the old copy and restore to an unused name or another folder. Restoring consumes that version.

**Recycle bin** keeps deleted items for 30 days. Choose an item, check the destination and select **Restore**. If its original folder is gone, use **Up one level** to reach an existing folder. The bin and versions share the Library drive. Keep a [separate backup](cloud.md#protect-the-library-first).

## Share a folder

Select a top-level folder with a simple name and choose **Share via SMB**. This prepares read-only access for the authenticated harbor account. The server administrator must [configure and reload Samba](development.md#storage-on-linux) after adding or removing a share. Verify access from a second device before reusing a folder name. Use **Shared files** to review private links separately.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| Cannot open this location | Check the connection, original mount and folder permissions. Select **Try again** or return to **Library**. |
| Low space | Check **Drives** and verify your backup before moving data. Items in the recycle bin still use space. |
| Connection lost during an upload | Reopen the destination and check the file and its size before selecting it again. |
| Share still visible after removal | Ask the administrator to check and reload the Samba configuration and verify access from another device. |

Use **Drives** for Linux setup guidance. Mounting USB and network volumes, combining drives and connecting cloud storage are [host operations](development.md#storage-on-linux). Changing the Library mount does not migrate data. Harbor does not format or repartition disks from the dashboard.
