const status = document.querySelector("#status");
const preview = document.querySelector("#preview");
const editor = document.querySelector("#editor");
const download = document.querySelector("#download");
const app = window.Telegram?.WebApp;
app?.ready();

const token = new URLSearchParams(window.location.search).get("story");
if (!token || !/^[0-9]{1,12}\.[a-f0-9]{32}\.[a-f0-9]{64}$/.test(token)) {
  status.textContent =
    "Ссылка недействительна. Подготовьте сторис заново в журнале.";
} else {
  const imageUrl = new URL(
    `/api/v1/trainings/story-media/${token}`,
    window.location.origin,
  ).href;
  const canOpenEditor =
    !!app?.initData &&
    typeof app.shareToStory === "function" &&
    app.isVersionAtLeast("7.8");
  preview.onload = () => {
    preview.hidden = false;
    download.href = imageUrl;
    download.hidden = false;
    editor.hidden = !canOpenEditor;
    status.textContent = canOpenEditor
      ? "В редакторе можно выбрать, кто увидит сторис, и опубликовать её."
      : "Скачайте JPG и добавьте его в историю из галереи.";
  };
  preview.onerror = () => {
    status.textContent =
      "Картинка недоступна. Отправьте сторис заново из журнала.";
  };
  editor.onclick = () => {
    try {
      app.shareToStory(imageUrl);
    } catch {
      status.textContent =
        "Редактор не открылся. Скачайте JPG и добавьте его из галереи.";
    }
  };
  preview.src = imageUrl;
}
