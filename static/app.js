"use strict";

const form = document.querySelector("#render-form");
const controls = document.querySelector("#form-controls");
const input = document.querySelector("#images");
const drop = document.querySelector("#drop");
const list = document.querySelector("#files");
const fileError = document.querySelector("#file-error");
const submit = document.querySelector("#submit");
const loader = document.querySelector("#loader");
const loaderFile = document.querySelector("#loader-file");
const loaderStage = document.querySelector("#loader-stage");
const loaderCount = document.querySelector("#loader-count");
const loaderProgress = document.querySelector("#loader-progress");
const status = document.querySelector("#status");
const results = document.querySelector("#results");
const exportsList = document.querySelector("#exports");
const allowed = /\.(jpe?g|png|webp|tiff?|bmp)$/i;
const maxBytes = 30 * 1024 * 1024;
let selection = [];

function showSelection() {
  list.replaceChildren();
  for (const [index, file] of selection.entries()) {
    const row = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = file.name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Убрать";
    remove.setAttribute("aria-label", `Убрать ${file.name}`);
    remove.addEventListener("click", () => {
      selection.splice(index, 1);
      showSelection();
      (list.querySelectorAll("button")[index] || list.querySelector("button") || input).focus();
    });
    row.append(name, remove);
    list.append(row);
  }
  list.hidden = selection.length === 0;
  submit.disabled = selection.length === 0;
}

function addFiles(files) {
  const rejected = [];
  for (const file of files) {
    if (!allowed.test(file.name) || file.size === 0 || file.size > maxBytes) {
      rejected.push(file.name);
    } else if (!selection.some(item => item.name === file.name &&
                                       item.size === file.size && item.lastModified === file.lastModified)) {
      selection.push(file);
    }
  }
  fileError.hidden = rejected.length === 0;
  fileError.textContent = rejected.length
    ? `Неподходящие файлы (проверьте формат и размер): ${rejected.join(", ")}.`
    : "";
  showSelection();
}

input.addEventListener("change", () => {
  addFiles(input.files);
  input.value = "";
});

drop.addEventListener("dragover", event => {
  event.preventDefault();
  if (!controls.disabled) drop.classList.add("dragging");
});
drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
drop.addEventListener("drop", event => {
  event.preventDefault();
  drop.classList.remove("dragging");
  if (!controls.disabled) addFiles(event.dataTransfer.files);
});

const exportsStorageKey = "postcard_exports";

function loadSavedExports() {
  try {
    const raw = sessionStorage.getItem(exportsStorageKey);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function saveExport(entry) {
  try {
    const items = loadSavedExports();
    items.push(entry);
    sessionStorage.setItem(exportsStorageKey, JSON.stringify(items));
  } catch {
    // Ignore storage quota / privacy mode errors
  }
}

function addResult(file, archive, error, persist = true) {
  const row = document.createElement("li");
  const name = document.createElement("span");
  name.textContent = file.name;
  row.append(name);
  if (archive) {
    const link = document.createElement("a");
    link.href = archive.url;
    link.download = archive.name;
    link.textContent = "Скачать ZIP";
    link.setAttribute("aria-label", `Скачать ZIP для ${file.name}`);
    row.append(link);
  } else {
    const message = document.createElement("small");
    message.className = "error";
    message.textContent = error;
    name.append(message);
  }
  exportsList.prepend(row);
  results.hidden = false;
  if (persist && archive) {
    saveExport({ fileName: file.name, archive });
  }
}

for (const item of loadSavedExports()) {
  addResult({ name: item.fileName }, item.archive, null, false);
}

async function renderCard(options) {
  const response = await fetch("/api/render", {
    method: "POST",
    headers: {Accept: "application/x-ndjson"},
    body: options,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(typeof payload?.detail === "string" ? payload.detail : "Не удалось собрать файлы.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let outcome;
  try {
    while (true) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.type === "progress") {
          loaderStage.textContent = event.stage;
          loaderCount.textContent = `${event.completed} / ${event.total}`;
          loaderProgress.max = event.total;
          loaderProgress.value = event.completed;
        } else {
          outcome = event;
        }
      }
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
  if (outcome?.type !== "complete") {
    throw new Error(outcome?.message ?? "Связь прервалась. Попробуйте снова.");
  }
  loaderProgress.value = loaderProgress.max;
  return outcome.archive;
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (!selection.length || controls.disabled) return;
  const options = new FormData(form);
  const pending = selection.slice();
  const failed = [];
  controls.disabled = true;
  submit.textContent = "Обработка…";
  fileError.hidden = true;
  status.textContent = "";
  loader.hidden = false;
  try {
    for (const [index, file] of pending.entries()) {
      loaderFile.textContent = `Файл ${index + 1} из ${pending.length} · ${file.name}`;
      loaderStage.textContent = "Загрузка изображения";
      loaderCount.textContent = "";
      loaderProgress.removeAttribute("value");
      options.set("image", file);
      try {
        addResult(file, await renderCard(options));
      } catch (error) {
        addResult(file, null, error.message);
        failed.push(file);
      }
    }
  } finally {
    selection = failed;
    controls.disabled = false;
    submit.textContent = "Собрать открытки";
    loader.hidden = true;
    showSelection();
    status.textContent = `Готово архивов: ${pending.length - failed.length} из ${pending.length}.`;
  }
});
