(() => {
  const form = document.getElementById("photo-upload-form");
  const trigger = document.getElementById("photo-upload-trigger");
  const fileInput = document.getElementById("photo-upload-files");
  const folderInput = document.getElementById("photo-upload-folder");
  const sourceDialog = document.getElementById("photo-upload-source-dialog");
  const sourceSelect = document.getElementById("photo-upload-source");
  const chooseButton = document.getElementById("photo-upload-choose");
  const cancelButton = document.getElementById("photo-upload-cancel");
  const status = document.getElementById("photo-upload-status");
  const progress = document.getElementById("photo-upload-progress");
  const errors = document.getElementById("photo-upload-errors");
  const errorSummary = document.getElementById("photo-upload-errors-summary");
  const errorList = document.getElementById("photo-upload-errors-list");
  const folderSupport = document.getElementById("photo-upload-folder-support");
  const progressDialog = document.getElementById("photo-upload-progress-dialog");
  const closeButton = document.getElementById("photo-upload-close");

  if (
    !(form instanceof HTMLFormElement) ||
    !(trigger instanceof HTMLButtonElement) ||
    !(fileInput instanceof HTMLInputElement) ||
    !(folderInput instanceof HTMLInputElement) ||
    !(sourceSelect instanceof HTMLSelectElement) ||
    !(chooseButton instanceof HTMLButtonElement) ||
    !(cancelButton instanceof HTMLButtonElement) ||
    !(status instanceof HTMLElement) ||
    !(errors instanceof HTMLDetailsElement) ||
    !(errorSummary instanceof HTMLElement) ||
    !(errorList instanceof HTMLUListElement) ||
    !(folderSupport instanceof HTMLElement) ||
    !(progressDialog instanceof HTMLDialogElement) ||
    !(closeButton instanceof HTMLButtonElement) ||
    !(progress instanceof HTMLProgressElement)
  ) {
    return;
  }

  const supportsFolderSelection = "webkitdirectory" in folderInput;
  const folderOption = sourceSelect.querySelector('option[value="folder"]');
  if (!supportsFolderSelection && folderOption instanceof HTMLOptionElement) {
    folderOption.disabled = true;
    folderSupport.hidden = false;
  }

  const knownPhotoExtensions = new Set([
    ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff",
    ".heic", ".heif", ".webp", ".avif",
  ]);

  function isPhotoCandidate(file) {
    const dot = file.name.lastIndexOf(".");
    const extension = dot >= 0 ? file.name.slice(dot).toLowerCase() : "";
    return file.type.startsWith("image/") || knownPhotoExtensions.has(extension);
  }

  function fileLabel(file) {
    return file.webkitRelativePath || file.name;
  }

  function renderErrors(failures) {
    errorList.replaceChildren();
    failures.forEach((failure) => {
      const item = document.createElement("li");
      item.textContent = `${failure.name}: ${failure.message}`;
      errorList.appendChild(item);
    });
    errorSummary.textContent = `Show ${failures.length} upload failure${failures.length === 1 ? "" : "s"}`;
    errors.hidden = failures.length === 0;
  }

  let uploading = false;
  let uploadsCompletedSinceLastClose = false;

  function openProgressDialog() {
    errorList.replaceChildren();
    errors.hidden = true;
    progress.hidden = false;
    progress.value = 0;
    closeButton.disabled = true;
    uploadsCompletedSinceLastClose = false;
    if (typeof progressDialog.showModal === "function" && !progressDialog.open) {
      progressDialog.showModal();
    }
  }

  function finishProgressDialog(photoCount) {
    uploading = false;
    progress.value = photoCount;
    progress.hidden = photoCount === 0;
    closeButton.disabled = false;
    closeButton.focus();
  }

  async function uploadFiles(selectedFiles) {
    errorList.replaceChildren();
    errors.hidden = true;
    progress.hidden = false;
    progress.value = 0;
    uploading = true;
    openProgressDialog();
    const photoFiles = selectedFiles.filter(isPhotoCandidate);
    const skipped = selectedFiles.length - photoFiles.length;
    if (photoFiles.length === 0) {
      status.textContent = selectedFiles.length === 0
        ? "No files selected."
        : `No supported photo files found. Ignored ${skipped} non-photo file${skipped === 1 ? "" : "s"}.`;
      progress.hidden = true;
      finishProgressDialog(0);
      return;
    }

    progress.max = photoFiles.length;

    const csrfToken = form.querySelector('input[name="csrf_token"]');
    const profileId = form.querySelector('input[name="profile_id"]');
    if (!(csrfToken instanceof HTMLInputElement) || !(profileId instanceof HTMLInputElement)) {
      status.textContent = `Upload is unavailable because required form data is missing.`;
      finishProgressDialog(0);
      return;
    }

    trigger.disabled = true;
    const failures = [];
    let added = 0;
    let successfulFiles = 0;
    let hasAddedCount = true;
    let completed = 0;

    for (const file of photoFiles) {
      completed += 1;
      status.textContent = `Uploading photo ${completed} of ${photoFiles.length}: ${fileLabel(file)}`;
      progress.value = completed - 1;
      const body = new FormData();
      body.append("csrf_token", csrfToken.value);
      body.append("profile_id", profileId.value);
      body.append("file", file, file.name);

      try {
        const response = await fetch(form.action, {
          method: "POST",
          body,
          credentials: "same-origin",
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok || payload?.ok !== true) {
          const message = payload?.error?.message;
          failures.push({
            name: fileLabel(file),
            message: typeof message === "string"
              ? message
              : `Upload failed (HTTP ${response.status}).`,
          });
          continue;
        }
        successfulFiles += 1;
        const count = payload.data?.added;
        if (Number.isInteger(count) && count >= 0) {
          added += count;
        } else {
          hasAddedCount = false;
        }
      } catch {
        failures.push({
          name: fileLabel(file),
          message: "The upload request failed. Check the connection and try again.",
        });
      }
    }

    const parts = [`Finished processing ${photoFiles.length} photo file${photoFiles.length === 1 ? "" : "s"}.`];
    parts.push(hasAddedCount
      ? `Importer added ${added} photo${added === 1 ? "" : "s"} from ${successfulFiles} successful upload${successfulFiles === 1 ? "" : "s"}.`
      : `${successfulFiles} upload${successfulFiles === 1 ? "" : "s"} succeeded; the importer did not return an added-photo count.`);
    if (skipped > 0) {
      parts.push(`Ignored ${skipped} non-photo file${skipped === 1 ? "" : "s"}.`);
    }
    if (failures.length > 0) {
      parts.push(`${failures.length} upload${failures.length === 1 ? "" : "s"} failed.`);
      if (successfulFiles > 0) {
        parts.push("Refresh the page after reviewing the errors to see successful imports.");
      }
    }
    status.textContent = parts.join(" ");
    renderErrors(failures);
    trigger.disabled = false;
    finishProgressDialog(photoFiles.length);

    if (successfulFiles > 0) {
      uploadsCompletedSinceLastClose = true;
    }
    if (successfulFiles > 0 && failures.length === 0) {
      window.setTimeout(() => window.location.reload(), 1500);
    }
  }

  trigger.addEventListener("click", () => {
    if (typeof sourceDialog.showModal === "function") {
      sourceDialog.showModal();
      return;
    }
    status.textContent = "Photo selection is not supported by this browser.";
  });

  cancelButton.addEventListener("click", () => sourceDialog.close());
  closeButton.addEventListener("click", () => {
    if (!uploading) progressDialog.close();
  });
  progressDialog.addEventListener("cancel", (event) => {
    if (uploading) event.preventDefault();
  });
  progressDialog.addEventListener("close", () => {
    if (uploadsCompletedSinceLastClose) {
      uploadsCompletedSinceLastClose = false;
      window.location.reload();
    }
  });
  chooseButton.addEventListener("click", () => {
    const picker = sourceSelect.value === "folder" ? folderInput : fileInput;
    if (picker === folderInput && !supportsFolderSelection) {
      status.textContent = "Folder selection is not supported by this browser.";
      sourceDialog.close();
      return;
    }
    sourceDialog.close();
    picker.click();
  });

  [fileInput, folderInput].forEach((picker) => {
    picker.addEventListener("change", () => {
      const selectedFiles = Array.from(picker.files || []);
      picker.value = "";
      if (selectedFiles.length > 0) {
        uploadFiles(selectedFiles);
      }
    });
  });
})();
