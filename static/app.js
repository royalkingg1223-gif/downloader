"use strict";

(() => {
  const STAGES = ["downloading", "inspecting", "converting", "validating"];
  const POLL_INTERVAL_MS = 750;

  const healthBanner = document.getElementById("health-banner");
  const healthMessage = document.getElementById("health-message");
  const healthCommand = document.getElementById("health-command");

  const inputCard = document.getElementById("input-card");
  const convertForm = document.getElementById("convert-form");
  const tabButtons = Array.from(document.querySelectorAll(".tab"));
  const panelLink = document.getElementById("panel-link");
  const panelUpload = document.getElementById("panel-upload");
  const urlInput = document.getElementById("url-input");
  const urlHint = document.getElementById("url-hint");

  const fileInput = document.getElementById("file-input");
  const dropZone = document.getElementById("drop-zone");
  const dropEmpty = document.getElementById("drop-empty");
  const dropSelected = document.getElementById("drop-selected");
  const fileNameEl = document.getElementById("file-name");
  const fileSizeEl = document.getElementById("file-size");
  const clearFileBtn = document.getElementById("clear-file-btn");

  const formatCards = Array.from(document.querySelectorAll(".format-card"));
  const convertBtn = document.getElementById("convert-btn");

  const runningCard = document.getElementById("running-card");
  const stepItems = Array.from(document.querySelectorAll(".step"));
  const progressTrack = runningCard.querySelector(".progress-track");
  const progressFill = document.getElementById("progress-fill");
  const progressPct = document.getElementById("progress-pct");
  const jobTitleEl = document.getElementById("job-title");

  const doneCard = document.getElementById("done-card");
  const doneSummary = document.getElementById("done-summary");
  const fixesList = document.getElementById("fixes-list");
  const checksSummary = document.getElementById("checks-summary");
  const checksList = document.getElementById("checks-list");
  const downloadLink = document.getElementById("download-link");
  const convertAnotherBtn = document.getElementById("convert-another-btn");

  const errorCard = document.getElementById("error-card");
  const errorMessage = document.getElementById("error-message");
  const tryAgainBtn = document.getElementById("try-again-btn");

  let activeTab = "link";
  let selectedFormat = "mp4";
  let selectedFile = null;
  let pollTimer = null;
  let isSubmitting = false;

  function isValidHttpUrl(raw) {
    const trimmed = raw.trim();
    if (!trimmed) return false;
    try {
      const parsed = new URL(trimmed);
      return (parsed.protocol === "http:" || parsed.protocol === "https:") && Boolean(parsed.host);
    } catch {
      return false;
    }
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let idx = 0;
    let val = bytes;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx += 1;
    }
    return `${val >= 10 || idx === 0 ? val.toFixed(idx === 0 ? 0 : 1) : val.toFixed(1)} ${units[idx]}`;
  }

  function formatDuration(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";
    const total = Math.round(seconds);
    const hrs = Math.floor(total / 3600);
    const mins = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    if (hrs > 0) {
      return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    }
    return `${mins}:${String(secs).padStart(2, "0")}`;
  }

  function createCheckSvg(passed) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", "12");
    svg.setAttribute("height", "12");
    svg.setAttribute("viewBox", "0 0 12 12");
    svg.setAttribute("fill", "none");
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add("check-icon");
    if (!passed) svg.classList.add("fail");

    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    if (passed) {
      path.setAttribute("d", "M2.5 6.2L5 8.7L9.5 3.3");
    } else {
      path.setAttribute("d", "M3 3L9 9M9 3L3 9");
    }
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "1.6");
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
    svg.appendChild(path);
    return svg;
  }

  function updateConvertButton() {
    if (isSubmitting) {
      convertBtn.disabled = true;
      return;
    }
    if (activeTab === "link") {
      const val = urlInput.value.trim();
      const valid = isValidHttpUrl(val);
      convertBtn.disabled = !valid;
      if (val && !valid) {
        urlHint.textContent = "Enter a valid http:// or https:// URL.";
        urlHint.classList.remove("hidden");
      } else {
        urlHint.classList.add("hidden");
      }
    } else {
      convertBtn.disabled = selectedFile === null;
    }
  }

  function setTab(tab) {
    activeTab = tab;
    for (const btn of tabButtons) {
      const isSelected = btn.dataset.tab === tab;
      btn.classList.toggle("active", isSelected);
      btn.setAttribute("aria-selected", String(isSelected));
    }
    panelLink.classList.toggle("hidden", tab !== "link");
    panelUpload.classList.toggle("hidden", tab !== "upload");
    updateConvertButton();
  }

  function setSelectedFormat(fmt, moveFocus = false) {
    selectedFormat = fmt;
    for (const card of formatCards) {
      const match = card.dataset.format === fmt;
      card.classList.toggle("selected", match);
      card.setAttribute("aria-checked", String(match));
      card.tabIndex = match ? 0 : -1;
      if (match && moveFocus) {
        card.focus();
      }
    }
  }

  function setSelectedFile(file) {
    selectedFile = file || null;
    if (selectedFile) {
      fileNameEl.textContent = selectedFile.name;
      fileSizeEl.textContent = formatBytes(selectedFile.size);
      dropEmpty.classList.add("hidden");
      dropSelected.classList.remove("hidden");
    } else {
      fileInput.value = "";
      dropEmpty.classList.remove("hidden");
      dropSelected.classList.add("hidden");
    }
    updateConvertButton();
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function showView(viewName) {
    inputCard.classList.toggle("hidden", viewName !== "input");
    runningCard.classList.toggle("hidden", viewName !== "running");
    doneCard.classList.toggle("hidden", viewName !== "done");
    errorCard.classList.toggle("hidden", viewName !== "error");
  }

  function renderRunning(job) {
    showView("running");
    const stageIdx = STAGES.indexOf(job.stage);
    for (let i = 0; i < stepItems.length; i += 1) {
      const stepEl = stepItems[i];
      stepEl.classList.remove("done", "current");
      if (stageIdx >= 0) {
        if (i < stageIdx) {
          stepEl.classList.add("done");
        } else if (i === stageIdx) {
          stepEl.classList.add("current");
        }
      }
    }
    const pct = Math.max(0, Math.min(100, Math.round(job.progress || 0)));
    progressFill.style.width = `${pct}%`;
    progressTrack.setAttribute("aria-valuenow", String(pct));
    progressPct.textContent = `${pct}%`;
    jobTitleEl.textContent = job.title || "";
  }

  function renderDone(jobId, job) {
    const r = job.report || {};
    const parts = [
      r.filename || "output",
      formatBytes(r.size_bytes || 0),
      formatDuration(r.duration || 0),
    ];
    if (r.width && r.height) {
      parts.push(`${r.width}×${r.height}`);
    }
    if (r.fps) {
      parts.push(r.fps);
    }
    if (r.codec_summary) {
      parts.push(r.codec_summary);
    }
    doneSummary.textContent = parts.join(" · ");

    fixesList.textContent = "";
    const fixes = r.fixes && r.fixes.length ? r.fixes : ["No re-encode needed"];
    for (const fix of fixes) {
      const li = document.createElement("li");
      li.className = "mono-item";
      li.appendChild(createCheckSvg(true));
      const span = document.createElement("span");
      span.textContent = fix;
      li.appendChild(span);
      fixesList.appendChild(li);
    }

    checksSummary.textContent = "";
    const passedCount = r.checks_passed ?? 0;
    const totalCount = r.checks_total ?? 0;
    checksSummary.appendChild(createCheckSvg(passedCount === totalCount && totalCount > 0));
    const summaryText = document.createElement("span");
    summaryText.textContent = `${passedCount}/${totalCount} passed`;
    checksSummary.appendChild(summaryText);

    checksList.textContent = "";
    for (const chk of r.checks || []) {
      const li = document.createElement("li");
      li.className = "mono-item";
      li.appendChild(createCheckSvg(Boolean(chk.passed)));
      const span = document.createElement("span");
      span.textContent = `${chk.name}: ${chk.message}`;
      li.appendChild(span);
      checksList.appendChild(li);
    }

    downloadLink.href = `/api/jobs/${encodeURIComponent(jobId)}/download`;
    downloadLink.setAttribute("download", r.filename || "");
    showView("done");
  }

  function renderError(message) {
    errorMessage.textContent = message || "Something went wrong while converting this file.";
    showView("error");
  }

  async function pollJob(jobId) {
    try {
      const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
      if (!resp.ok) {
        throw new Error("Could not read job status.");
      }
      const job = await resp.json();
      if (job.status === "done") {
        stopPolling();
        renderDone(jobId, job);
        return;
      }
      if (job.status === "error") {
        stopPolling();
        renderError(job.error);
        return;
      }
      renderRunning(job);
      pollTimer = setTimeout(() => pollJob(jobId), POLL_INTERVAL_MS);
    } catch (err) {
      stopPolling();
      renderError(err.message || "Lost connection to local server.");
    }
  }

  async function checkHealth() {
    try {
      const resp = await fetch("/api/health");
      const data = await resp.json();
      if (resp.ok) {
        healthBanner.classList.add("hidden");
        return;
      }
      const missing = [];
      if (!data.ffmpeg) missing.push("ffmpeg");
      if (!data.ffprobe) missing.push("ffprobe");
      if (!data.ytdlp) missing.push("yt-dlp");
      healthMessage.textContent = `Missing ${missing.join(", ")}. Install the missing dependencies and restart the server:`;
      const cmds = [];
      if (!data.ffmpeg || !data.ffprobe) cmds.push("winget install Gyan.FFmpeg");
      if (!data.ytdlp) cmds.push('pip install "yt-dlp[default]"');
      healthCommand.textContent = cmds.join("\n");
      healthCommand.classList.remove("hidden");
      healthBanner.classList.remove("hidden");
    } catch {
      healthMessage.textContent = "Could not reach the local backend server.";
      healthCommand.classList.add("hidden");
      healthBanner.classList.remove("hidden");
    }
  }

  // Tab events
  for (const btn of tabButtons) {
    btn.addEventListener("click", () => setTab(btn.dataset.tab));
  }

  // URL auto-trim on paste and input
  urlInput.addEventListener("paste", () => {
    setTimeout(() => {
      urlInput.value = urlInput.value.trim();
      updateConvertButton();
    }, 0);
  });
  urlInput.addEventListener("input", updateConvertButton);

  // Drop zone & file selection
  dropZone.addEventListener("click", (e) => {
    if (e.target === clearFileBtn) return;
    fileInput.click();
  });
  dropZone.addEventListener("keydown", (e) => {
    if (e.target === clearFileBtn) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  dropZone.addEventListener("dragenter", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-over");
  });
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-over");
  });
  dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("drag-over");
  });
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("drag-over");
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) setSelectedFile(file);
  });
  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    if (file) setSelectedFile(file);
  });
  clearFileBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    setSelectedFile(null);
  });

  // Format radio group (click + arrow navigation)
  formatCards.forEach((card, index) => {
    card.addEventListener("click", () => setSelectedFormat(card.dataset.format));
    card.addEventListener("keydown", (e) => {
      let nextIdx = null;
      if (e.key === "ArrowRight" || e.key === "ArrowDown") {
        nextIdx = (index + 1) % formatCards.length;
      } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
        nextIdx = (index - 1 + formatCards.length) % formatCards.length;
      }
      if (nextIdx !== null) {
        e.preventDefault();
        setSelectedFormat(formatCards[nextIdx].dataset.format, true);
      }
    });
  });

  // Form submit
  convertForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (convertBtn.disabled || isSubmitting) return;

    const formData = new FormData();
    formData.append("format", selectedFormat);
    if (activeTab === "link") {
      const cleaned = urlInput.value.trim();
      urlInput.value = cleaned;
      formData.append("url", cleaned);
    } else if (selectedFile) {
      formData.append("file", selectedFile);
    }

    isSubmitting = true;
    updateConvertButton();

    renderRunning({
      stage: activeTab === "link" ? "downloading" : "inspecting",
      progress: 0,
      title: activeTab === "link" ? urlInput.value.trim() : (selectedFile ? selectedFile.name : ""),
    });

    try {
      const resp = await fetch("/api/jobs", {
        method: "POST",
        body: formData,
      });
      const payload = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(payload.detail || "Could not start conversion.");
      }
      pollJob(payload.id);
    } catch (err) {
      renderError(err.message || "Request failed.");
    } finally {
      isSubmitting = false;
      updateConvertButton();
    }
  });

  convertAnotherBtn.addEventListener("click", () => {
    stopPolling();
    urlInput.value = "";
    setSelectedFile(null);
    showView("input");
    updateConvertButton();
  });

  tryAgainBtn.addEventListener("click", () => {
    stopPolling();
    showView("input");
    updateConvertButton();
  });

  checkHealth();
  updateConvertButton();
})();
