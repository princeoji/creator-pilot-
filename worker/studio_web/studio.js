const $ = (name) => document.querySelector(name);
const content = $("#content");
const names = {drive: "Google Drive", youtube: "YouTube", instagram: "Instagram"};
const labels = {draft: "Awaiting review", approved: "Approved", scheduled: "Scheduled",
  running: "Publishing", posted: "Posted", rejected: "Rejected", needs_review: "Needs review"};
let state;
let nextTopic = "";
let playerUrl;
let chosenFolder;
let calendarDate;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function link(text, url) {
  const element = node("a", text);
  element.href = url;
  if (url.startsWith("https://")) {
    element.target = "_blank";
    element.rel = "noopener noreferrer";
  }
  return element;
}

async function api(path, data, format = "json") {
  const response = await fetch(path, data === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const error = new Error(typeof payload.error === "string" ? payload.error : "Request did not complete");
    error.status = response.status;
    throw error;
  }
  return format === "blob" ? response.blob() : response.json();
}

function notify(message, error = false) {
  const feedback = $("#feedback");
  feedback.textContent = message;
  feedback.hidden = !message;
  feedback.classList.toggle("error", error);
}

async function handle(button, action) {
  if (button) button.disabled = true;
  notify("");
  try {
    await action();
  } catch (error) {
    if (error.status === 401) showLogin("Your session ended. Sign in again.");
    else notify(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

function control(text, action, className) {
  const button = node("button", text, className);
  button.type = "button";
  button.addEventListener("click", () => handle(button, action));
  return button;
}

function rows(target, items, make, empty) {
  target.replaceChildren(...(items.length ? items.map(make) : [node("p", empty, "muted")]));
}

function dateTime(unix, zone = state.settings.timezone) {
  return new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short", timeZone: zone})
    .format(unix * 1000);
}

function input(form, name) { return form.elements.namedItem(name); }
function formValues(form) { return Object.fromEntries(new FormData(form)); }
function split(text, separator) { return (text || "").split(separator).map(value => value.trim()).filter(Boolean); }

function bindSubmit(form, action) {
  form.addEventListener("submit", event => {
    event.preventDefault();
    handle(event.submitter, () => action(formValues(form), event.submitter));
  });
}

function showLogin(message = "") {
  state = undefined;
  $("#studio").hidden = true;
  $("#login").hidden = false;
  $("#login-error").textContent = message;
}

async function health() {
  const result = await api("/health");
  const status = $("#worker-status");
  status.textContent = result.worker ? "Worker online" : "Worker has no recent heartbeat";
  status.classList.toggle("good", result.worker);
}

async function refresh(render = true) {
  state = await api("/api/studio");
  $("#login").hidden = true;
  $("#studio").hidden = false;
  if (render) showPage();
  await health().catch(() => {});
}

$("#signin").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = event.submitter;
  button.disabled = true;
  try {
    await api("/api/login", formValues(form));
    form.reset();
    await refresh();
  } catch (error) {
    $("#login-error").textContent = error.status === 401 ? "The workspace password is incorrect." : error.message;
  } finally {
    button.disabled = false;
  }
});
$("#signout").addEventListener("click", event => handle(event.currentTarget, async () => {
  await api("/api/logout", {});
  showLogin();
}));
$("#refresh").addEventListener("click", event => handle(event.currentTarget, async () => {
  await refresh(!["create", "settings", "drive", "trends"].includes(location.hash.slice(1)));
  notify("Workspace refreshed.");
}));

function summary(draft) {
  const status = draft.media_state === "ready" ? labels[draft.status] : draft.media_state;
  const row = node("article", null, "row");
  const header = node("div", null, "row-header");
  header.append(node("h3", draft.topic), node("span", status || draft.status,
    "pill" + (draft.status === "posted" ? " good" : draft.error || draft.result && draft.status === "needs_review" ? " warning" : "")));
  row.append(header, node("p", (draft.source === "drive" ? "Google Drive" : "Stock composition") +
    (draft.due ? " · " + dateTime(draft.due) : ""), "muted"));
  if (draft.error) row.append(node("p", draft.error));
  if (draft.result && draft.status === "needs_review") row.append(node("p", draft.result));
  return row;
}

function overview() {
  const active = state.drafts.filter(draft => draft.media_state !== "deleted");
  const totals = [["Drafts", active.filter(draft => draft.status === "draft").length],
    ["Scheduled", active.filter(draft => draft.status === "scheduled").length],
    ["Confirmed posts", state.drafts.reduce((sum, draft) => sum +
      draft.deliveries.filter(delivery => delivery.state === "posted").length, 0)]];
  $("#metrics").append(...totals.map(([label, count]) => {
    const card = node("div", null, "metric");
    card.append(node("strong", count), node("span", label));
    return card;
  }));
  const checks = [["Set your content niche", state.settings.niche, "#settings"],
    ["Install an English or Hindi voice", state.voices.length, "#create"],
    ["Connect a publishing account", state.accounts.some(account => account.platform !== "drive"), "#accounts"],
    ["Configure posting times", state.settings.times.length, "#settings"]];
  $("#checklist").append(...checks.map(([label, done, url]) => {
    const item = node("div", null, "row-header");
    item.append(link(label, url), node("span", done ? "Ready" : "Pending", done ? "pill good" : "pill"));
    return item;
  }));
  rows($("#recent"), active.slice(0, 4), summary, "No drafts yet.");
}

function discover() {
  const form = $("#trend-form");
  input(form, "niche").value = state.settings.niche;
  const instagramAction = $("#instagram-signal-action");
  if (state.accounts.some(account => account.platform === "instagram")) {
    instagramAction.append(control("Load Reel signals", async () => {
      const result = await api("/api/trends/instagram?" + new URLSearchParams({niche: input(form, "niche").value}));
      if (!form.isConnected) return;
      rows($("#instagram-signal-results"), result.items, item => {
        const row = node("article", null, "row");
        const title = node("h3");
        let url;
        try { url = new URL(item.url); } catch { url = undefined; }
        title.append(url?.origin === "https://www.instagram.com" ? link(item.title, url.href) : node("span", item.title));
        const counts = item.engagement == null ? "Engagement unavailable" :
          Number(item.likes).toLocaleString() + " likes · " + Number(item.comments).toLocaleString() + " comments";
        row.append(title, node("p", counts + (item.multiple == null ? "" :
          " · " + item.multiple + "× your recent Reel median"), "muted"));
        if (item.title !== "Instagram Reel") row.append(control("Use topic", () => {
          nextTopic = item.title;
          location.hash = "create";
        }));
        return row;
      }, "No recent Reels match this niche.");
    }));
  } else {
    instagramAction.append(link("Connect Instagram", "#accounts"));
  }
  const ideas = form.querySelector("[data-action=ideas]");
  ideas.addEventListener("click", () => handle(ideas, async () => {
    const result = await api("/api/script", {topic: input(form, "niche").value, mode: "ideas", language: "en"});
    $("#idea-panel").hidden = false;
    rows($("#idea-results"), result.ideas, idea => control(idea, () => {
      nextTopic = idea;
      location.hash = "create";
    }), "No AI suggestions generated.");
    notify("Ideas suggested by " + result.provider + ".");
  }));
  bindSubmit(form, async values => {
    values.region = values.region.toUpperCase();
    values.channels = split(values.channels, ",").join(",");
    const result = await api("/api/trends?" + new URLSearchParams(values));
    rows($("#trend-results"), result.items, item => {
      const row = node("article", null, "row");
      const title = node("h3");
      title.append(link(item.title, "https://www.youtube.com/watch?v=" + encodeURIComponent(item.id)));
      row.append(title, node("p", [item.channel, item.views == null ? "Views unavailable" :
        Number(item.views).toLocaleString() + " views", item.multiple == null ? "" :
        item.multiple + "× recent channel median"].filter(Boolean).join(" · "), "muted"),
      control("Use topic", () => {
        nextTopic = item.title;
        if (location.hash === "#create") showPage();
        else location.hash = "create";
      }));
      return row;
    }, "No matching YouTube topics. Try a broader niche.");
  });
}

function options(select, voices, empty) {
  select.replaceChildren();
  if (empty) select.add(new Option(empty, ""));
  for (const voice of voices) select.add(new Option(voice.label + " · " + voice.license, voice.id));
}

function compose() {
  const form = $("#create-form");
  const value = name => input(form, name).value;
  const updateVoices = () => options(input(form, "voice"), state.voices.filter(v => v.language === value("language")),
    "Select an installed voice");
  updateVoices();
  options(input(form, "music"), state.music, "No soundtrack");
  input(form, "language").addEventListener("change", updateVoices);
  input(form, "topic").value = nextTopic;
  nextTopic = "";
  const action = (name, operation) => {
    const button = form.querySelector('[data-action="' + name + '"]');
    button.addEventListener("click", () => handle(button, operation));
  };
  const selectedStock = new Map();
  const shotPhrases = () => split(value("shots"), "\n");
  const sceneField = input(form, "stock_scene");
  const clearStock = form.querySelector("[data-action=clear-stock]");
  function selectionText() {
    const selected = selectedStock.get(sceneField.value);
    $("#stock-selection").textContent = selected ? "Scene " + (Number(sceneField.value) + 1) +
      " uses Pexels clip " + selected.id + "." : "The worker picks a clip for each unselected scene.";
    clearStock.hidden = !selected;
  }
  function updateScenes() {
    const current = sceneField.value;
    const shots = shotPhrases();
    for (const [index, selection] of selectedStock) {
      if (shots[Number(index)] !== selection.phrase) selectedStock.delete(index);
    }
    sceneField.replaceChildren(...shots.map((phrase, index) => new Option("Scene " + (index + 1) + " · " + phrase, index)));
    if (shots[Number(current)] && current) sceneField.value = current;
    $("#stock-results").replaceChildren();
    selectionText();
  }
  input(form, "shots").addEventListener("input", updateScenes);
  sceneField.addEventListener("change", () => { $("#stock-results").replaceChildren(); selectionText(); });
  clearStock.addEventListener("click", () => {
    selectedStock.delete(sceneField.value);
    selectionText();
  });
  updateScenes();
  action("generate", async () => {
    const result = await api("/api/script", {topic: value("topic"), language: value("language")});
    for (const name of ["title", "narration", "caption"]) input(form, name).value = result[name];
    input(form, "hashtags").value = result.hashtags.join(" ");
    input(form, "shots").value = result.shots.join("\n");
    updateScenes();
    notify("Script suggestion generated by " + result.provider + ".");
  });
  action("hooks", async () => {
    const result = await api("/api/script", {topic: value("topic"), language: value("language"), mode: "hooks"});
    rows($("#hook-results"), result.hooks, hook => control(hook, () => {
      input(form, "narration").value = (hook + "\n" + value("narration")).slice(0, 1200);
      input(form, "narration").focus();
    }), "No hooks generated.");
    notify("Hook suggestions generated by " + result.provider + ".");
  });
  action("voice", async () => {
    const sample = value("narration").slice(0, 220) || (value("language") === "hi" ?
      "यह आपकी चुनी हुई आवाज़ का नमूना है।" : "This is a preview of your selected voice.");
    const blob = await api("/api/voice", {voice: value("voice"), text: sample, speed: Number(value("speed"))}, "blob");
    if (playerUrl) URL.revokeObjectURL(playerUrl);
    playerUrl = URL.createObjectURL(blob);
    const player = $("#voice-preview");
    player.src = playerUrl;
    player.hidden = false;
    try { await player.play(); } catch { player.focus(); }
  });
  action("stock", async () => {
    const index = sceneField.value;
    const phrase = index === "" ? null : shotPhrases()[Number(index)];
    if (!phrase) throw new Error("Enter a stock search phrase.");
    const result = await api("/api/stock?" + new URLSearchParams({q: phrase}));
    if (!form.isConnected || sceneField.value !== index || shotPhrases()[Number(index)] !== phrase) return;
    rows($("#stock-results"), result.items, item => {
      const row = node("article", null, "row");
      let url;
      try { url = new URL(item.source); } catch { return node("p", "Clip link unavailable"); }
      if (url.origin !== "https://www.pexels.com") return node("p", "Clip link unavailable");
      row.append(node("h3", (item.creator || "Pexels") + " · Clip " + item.id),
        link("Preview on Pexels", url.href),
        control("Use this clip", () => {
          for (const [other, selection] of selectedStock) {
            if (other !== index && selection.id === item.id) {
              throw new Error("This clip is already selected for another scene.");
            }
          }
          selectedStock.set(index, {phrase, id: item.id});
          selectionText();
        }));
      return row;
    }, "No clips found.");
  });
  bindSubmit(form, async values => {
    const shots = shotPhrases();
    await api("/api/drafts", {...values, source: "stock", speed: Number(values.speed), shots,
      stock_ids: shots.map((_, index) => selectedStock.get(String(index))?.id ?? null),
      hashtags: split(values.hashtags, /\s+/)});
    await refresh(false);
    if (form.isConnected) location.hash = "drafts";
    notify("Video render queued.");
  });
}

function drive() {
  const form = $("#drive-form");
  const importForm = $("#import-form");
  options(input(importForm, "music"), state.music, "No soundtrack");
  if (state.settings.drive_folder) input(form, "folder").value = state.settings.drive_folder;
  if (!state.accounts.some(account => account.platform === "drive")) {
    form.before(link("Connect Google Drive", "#accounts"));
  }
  async function list(folder, kind, page = "") {
    const results = await api("/api/drive?" + new URLSearchParams({folder, kind, page}));
    const target = $("#drive-results");
    rows(target, results.files || [], file => {
      const row = node("article", null, "row row-header");
      row.append(node("span", file.name));
      if (kind === "folders") row.append(control("Open", async () => {
        input(form, "folder").value = file.id;
        await list(file.id, "folders");
      }));
      else if (file.used) row.append(node("span", "Imported", "pill"));
      else row.append(control("Prepare clip", () => {
        importForm.hidden = false;
        input(importForm, "file_id").value = file.id;
        input(importForm, "title").value = file.name.replace(/\.[^.]+$/, "").slice(0, 100);
        input(importForm, "title").focus();
      }));
      return row;
    }, kind === "folders" ? "No subfolders in this folder." : "No videos in this folder.");
    if (results.nextPageToken) target.append(control("Next page", () => list(folder, kind, results.nextPageToken)));
    if (folder !== "root") target.append(control("Use this folder in settings", () => {
      chosenFolder = folder;
      location.hash = "settings";
    }));
  }
  bindSubmit(form, (values, trigger) => list(values.folder, trigger?.value || "videos"));
  const metadata = importForm.querySelector("[data-action=metadata]");
  metadata.addEventListener("click", () => handle(metadata, async () => {
    const values = formValues(importForm);
    const result = await api("/api/script", {topic: values.title, language: values.language});
    input(importForm, "title").value = result.title;
    input(importForm, "caption").value = result.caption;
    input(importForm, "hashtags").value = result.hashtags.join(" ");
    notify("Metadata suggested from the title.");
  }));
  bindSubmit(importForm, async values => {
    await api("/api/drafts", {...values, source: "drive", hashtags: split(values.hashtags, /\s+/),
      trim_start: Number(values.trim_start), trim_length: Number(values.trim_length)});
    await refresh(false);
    if (importForm.isConnected) location.hash = "drafts";
    notify("Drive clip queued.");
  });
}

function check(name, label, checked) {
  const wrapper = node("label", null, "check");
  const field = node("input");
  Object.assign(field, {type: "checkbox", name, checked});
  wrapper.append(field, label);
  return wrapper;
}

function scheduleForm(draft) {
  const form = node("form");
  const legend = node("fieldset");
  legend.append(node("legend", "Publishing destinations"));
  for (const account of state.accounts.filter(account => account.platform !== "drive")) {
    legend.append(check(account.platform, names[account.platform], state.settings.platforms.includes(account.platform)));
  }
  const label = node("label", "Schedule in " + state.settings.timezone);
  const date = node("input");
  date.type = "datetime-local";
  date.name = "due";
  label.append(date);
  const actions = node("div", null, "actions");
  const submit = node("button", "Schedule", "primary");
  actions.append(submit, control("Publish now", () => schedule({}), "quiet"));
  form.append(legend, label, actions);
  async function schedule(values) {
    const data = formValues(form);
    const platforms = ["youtube", "instagram"].filter(platform => data[platform]);
    const timing = values.due ? {local_time: values.due} : {due: Math.floor(Date.now() / 1000)};
    await api("/api/drafts/" + draft.id + "/schedule", {platforms, ...timing});
    await refresh();
    notify("Publication scheduled.");
  }
  date.required = true;
  bindSubmit(form, schedule);
  return form;
}

function draftRow(draft) {
  const row = summary(draft);
  const actions = node("div", null, "actions");
  if (draft.media_state === "ready") {
    const details = node("details");
    details.append(node("summary", "Preview video"));
    details.addEventListener("toggle", () => {
      if (details.open && !details.querySelector("video")) {
        const video = node("video");
        video.controls = true;
        video.preload = "metadata";
        video.src = "/api/drafts/" + draft.id + "/video";
        details.append(video);
      }
    });
    const download = link("Download MP4", "/api/drafts/" + draft.id + "/video");
    download.download = "";
    details.append(download);
    if (draft.spec.captions_available) {
      const captions = link("Download SRT", "/api/drafts/" + draft.id + "/subtitles");
      captions.download = "";
      details.append(" · ", captions);
    }
    if (draft.spec.caption) details.append(node("p", draft.spec.caption));
    if (draft.spec.music_credit) {
      const {label, creator, license} = draft.spec.music_credit;
      details.append(node("p", "Music · " + label + " · " + creator + " · " + license, "muted"));
    }
    for (const source of draft.spec.attribution || []) {
      const address = new URL(source.source, location.origin);
      if (address.origin === "https://www.pexels.com") {
        const credit = node("p", "Footage by ");
        credit.append(link(source.creator, address.href), " · ", link("Pexels License", "https://www.pexels.com/license/"));
        details.append(credit);
      }
    }
    row.append(details);
  }
  const canUsePostingTime = state.publishing && !state.settings.paused && state.settings.times.length &&
    state.settings.platforms.length && state.settings.platforms.every(platform =>
      state.accounts.some(account => account.platform === platform));
  if (canUsePostingTime && draft.media_state === "ready" && ["draft", "approved"].includes(draft.status)) {
    actions.append(control(draft.status === "draft" ? "Approve for next posting time" : "Schedule for next posting time", async () => {
      const result = await api("/api/drafts/" + draft.id + "/next-slot", {});
      await refresh(false);
      calendarDate = calendarDay(result.due);
      location.hash = "calendar";
      notify("Scheduled for " + dateTime(result.due) + " in " + state.settings.timezone + ".");
    }));
  }
  async function review(approve) {
    await api("/api/drafts/" + draft.id + "/review", {approve});
    await refresh();
    notify(approve ? "Draft approved." : "Draft rejected. Approval streak reset.");
  }
  if (draft.status === "draft") {
    if (draft.media_state === "failed") actions.append(control("Retry render", async () => {
      await api("/api/drafts/" + draft.id + "/retry-render", {});
      await refresh();
      notify("Render queued again.");
    }));
    if (draft.media_state === "ready") {
      actions.append(control("Approve", () => review(true), "primary"));
      const details = node("details");
      const form = node("form");
      details.append(node("summary", "Edit post details"), form);
      for (const [name, labelText, max] of [["title", "Post title", 100],
        ["caption", "Post caption", 2000], ["hashtags", "Hashtags separated by spaces", 320]]) {
        const label = node("label", labelText);
        const field = node(name === "caption" ? "textarea" : "input");
        Object.assign(field, {name, maxLength: max, required: name === "title",
          value: Array.isArray(draft.spec[name]) ? draft.spec[name].join(" ") : draft.spec[name] || ""});
        label.append(field);
        form.append(label);
      }
      form.append(node("button", "Save post details", "primary"));
      bindSubmit(form, async values => {
        await api("/api/drafts/" + draft.id + "/metadata", {...values, hashtags: split(values.hashtags, /\s+/)});
        await refresh();
        notify("Post details saved.");
      });
      row.append(details);
    }
    actions.append(control("Reject", () => review(false), "danger"));
  }
  if (draft.status === "approved" && draft.media_state === "ready") {
    if (state.publishing && !state.settings.paused && state.accounts.some(account => account.platform !== "drive")) {
      const details = node("details");
      details.append(node("summary", "Schedule or publish now"), scheduleForm(draft));
      row.append(details);
    } else row.append(node("p", "Publishing requires an enabled worker and a connected social account.", "muted"));
  }
  if (["ready", "failed", "queued", "deleting"].includes(draft.media_state) && !["scheduled", "running"].includes(draft.status)) {
    actions.append(control("Delete media", async () => {
      if (!confirm("Delete this draft’s media from the workspace?")) return;
      await api("/api/drafts/" + draft.id + "/delete", {});
      await refresh();
      notify("Media deleted.");
    }, "quiet"));
  }
  row.append(actions);
  return row;
}

function calendarDay(unix) {
  const parts = new Intl.DateTimeFormat("en", {timeZone: state.settings.timezone, year: "numeric",
    month: "numeric", day: "numeric"}).formatToParts(unix * 1000);
  const values = Object.fromEntries(parts.map(part => [part.type, Number(part.value)]));
  return new Date(Date.UTC(values.year, values.month - 1, values.day));
}

function calendar() {
  $("#calendar-zone").textContent = "Schedule displayed in " + state.settings.timezone + ".";
  const today = calendarDay(Date.now() / 1000);
  calendarDate ??= today;
  const dayLabel = new Intl.DateTimeFormat(undefined, {dateStyle: "full", timeZone: "UTC"});
  const monthLabel = new Intl.DateTimeFormat(undefined, {month: "long", year: "numeric", timeZone: "UTC"});
  const weekdayLabel = new Intl.DateTimeFormat(undefined, {weekday: "short", timeZone: "UTC"});
  const dates = new Map();
  for (const draft of state.drafts.filter(draft => draft.due).sort((a, b) => a.due - b.due)) {
    const day = calendarDay(draft.due).getTime();
    if (!dates.has(day)) dates.set(day, []);
    dates.get(day).push(draft);
  }
  function agenda() {
    $("#calendar-day").textContent = dayLabel.format(calendarDate);
    rows($("#calendar-list"), dates.get(calendarDate.getTime()) || [], draft => {
      const row = summary(draft);
      if (draft.status === "scheduled") row.append(control("Cancel scheduled post", async () => {
        await api("/api/drafts/" + draft.id + "/cancel", {});
        await refresh();
        notify("Publication removed from the calendar.");
      }));
      return row;
    }, "No posts on this day.");
  }
  function display() {
    const year = calendarDate.getUTCFullYear();
    const month = calendarDate.getUTCMonth();
    const nav = $("#calendar-navigation");
    const move = offset => {
      calendarDate = new Date(Date.UTC(year, month + offset, 1));
      display();
      $("#calendar-navigation").children[offset < 0 ? 0 : 2].focus();
    };
    nav.replaceChildren(control("Previous month", () => move(-1)), node("h2", monthLabel.format(calendarDate)),
      control("Next month", () => move(1)), control("Today", () => { calendarDate = today; display(); }));
    const grid = $("#calendar-grid");
    grid.replaceChildren();
    for (let column = 0; column < 7; column++) {
      const weekday = new Date(Date.UTC(2026, 0, 5 + column));
      grid.append(node("span", weekdayLabel.format(weekday), "calendar-weekday"));
    }
    const firstDay = new Date(Date.UTC(year, month, 1));
    const leading = (firstDay.getUTCDay() + 6) % 7;
    for (let i = 0; i < leading; i++) grid.append(node("span"));
    const days = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    for (let position = 1; position <= days; position++) {
      const date = new Date(Date.UTC(year, month, position));
      const count = dates.get(date.getTime())?.length || 0;
      const button = control(position, () => {
        calendarDate = date;
        grid.querySelector("[aria-pressed=true]")?.setAttribute("aria-pressed", "false");
        button.setAttribute("aria-pressed", "true");
        agenda();
      }, "calendar-date");
      button.setAttribute("aria-label", dayLabel.format(date) + (count ? ", " + count + " posts" : ""));
      button.setAttribute("aria-pressed", String(+date === +calendarDate));
      if (+date === +today) button.setAttribute("aria-current", "date");
      if (count) button.append(node("small", count));
      grid.append(button);
    }
    agenda();
  }
  display();
}

function history() {
  rows($("#published-list"), state.drafts.filter(draft => draft.deliveries.length &&
    ["posted", "needs_review"].includes(draft.status)), draft => {
    const row = summary(draft);
    for (const delivery of draft.deliveries) {
      const entry = node("p", names[delivery.platform] + " · " + delivery.state +
        (delivery.posted_at ? " · " + dateTime(delivery.posted_at) : ""));
      if (delivery.remote_id && delivery.platform === "youtube") {
        entry.append(" · ", link("View video", "https://www.youtube.com/shorts/" + encodeURIComponent(delivery.remote_id)));
      } else if (delivery.remote_id) {
        entry.append(" · " + delivery.remote_id);
        if (delivery.permalink) {
          const url = new URL(delivery.permalink);
          if (url.origin === "https://www.instagram.com") entry.append(" · ", link("View Reel", url.href));
        }
      }
      row.append(entry);
      if (delivery.state === "unknown") {
        const form = node("form");
        const label = node("label", "Platform media ID for " + names[delivery.platform]);
        const field = node("input");
        Object.assign(field, {name: "remote_id", maxLength: 80, required: true});
        label.append(field);
        form.append(label, node("button", "Verify existing post"));
        bindSubmit(form, async values => {
          await api("/api/drafts/" + draft.id + "/reconcile", {...values, platform: delivery.platform});
          await refresh();
          notify("The connected account confirmed the post.");
        });
        row.append(form);
      }
    }
    if (draft.status === "needs_review" && draft.media_state === "ready" && state.publishing &&
        !state.settings.paused && draft.deliveries.some(delivery => ["blocked", "reserved"].includes(delivery.state))) {
      row.append(control("Retry unsubmitted deliveries", async () => {
        const result = await api("/api/drafts/" + draft.id + "/retry-delivery", {});
        await refresh();
        notify("Scheduled " + result.platforms.map(platform => names[platform]).join(" and ") + " for delivery.");
      }));
    }
    return row;
  }, "No deliveries recorded yet.");
}

async function integrationChecks(target) {
  const data = await api("/api/integrations");
  if (!target.isConnected) return;
  const providers = {ai: "AI generation", stock: "Pexels", trends: "YouTube trends", ...names};
  rows(target, Object.keys(providers), name => {
    const row = node("article", null, "row");
    row.append(node("h3", providers[name]));
    const ready = name in data.oauth ? data.connected.includes(name) : data.providers[name];
    if (name in data.oauth) {
      row.append(node("p", "OAuth callback URL: " + data.callback_base + name, "muted"));
      if (!data.oauth[name]) row.append(node("p", "Add the OAuth settings to the host.", "muted"));
    } else if (!ready) {
      row.append(node("p", "Add a provider key and enable the integration on the host.", "muted"));
    }
    const check = data.checks[name];
    const status = node("p", check ? check.detail + " · " + dateTime(check.checked_at) : "Awaiting a live check");
    row.append(status);
    if (ready) row.append(control("Run check", async () => {
      const result = await api("/api/integrations/" + name + "/check", {});
      status.textContent = result.detail + " · " + dateTime(result.checked_at);
    }));
    return row;
  }, "");
}

function connections() {
  const checks = $("#integration-checks");
  if (checks) integrationChecks(checks).catch(error => { checks.textContent = error.message; });
  rows($("#accounts-list"), Object.keys(names), platform => {
    const row = node("article", null, "row");
    row.append(node("h2", names[platform]));
    const account = state.accounts.find(item => item.platform === platform);
    row.append(node("p", account ? account.label : "Disconnected", "muted"));
    const actions = node("div", null, "actions");
    if (!account) actions.append(control("Connect", async () => {
      const result = await api("/api/connections/" + platform + "/authorize", {});
      location.assign(result.url);
    }, "primary"));
    else {
      if (platform !== "drive") actions.append(control("View recent posts", async () => {
        const result = await api("/api/connections/" + platform + "/recent");
        $("#analytics").hidden = false;
        rows($("#analytics-results"), result.items, item => {
          const itemRow = node("article", null, "row");
          const title = (item.caption || "Post " + item.id).slice(0, 150);
          let url;
          try { url = new URL(item.permalink); } catch { /* Some posts do not expose a link. */ }
          itemRow.append(url && ["https://www.instagram.com", "https://www.youtube.com"].includes(url.origin)
            ? link(title, url.href) : node("strong", title));
          const stats = [[item.viewCount, "views"], [item.likeCount ?? item.like_count, "likes"],
            [item.commentCount ?? item.comments_count, "comments"]];
          itemRow.append(node("p", stats.filter(([count]) => count != null)
            .map(([count, label]) => Number(count).toLocaleString() + " " + label).join(" · ") || "Metrics unavailable", "muted"));
          return itemRow;
        }, "No recent posts available.");
      }));
      actions.append(control("Disconnect", async () => {
        if (!confirm("Disconnect " + names[platform] + " from Creator Pilot?")) return;
        const result = await api("/api/connections/" + platform + "/disconnect", {});
        await refresh();
        notify(result.revoke || "Account disconnected.");
      }, "danger"));
    }
    row.append(actions);
    return row;
  }, "");
}

function preferences() {
  const form = $("#settings-form");
  const config = state.settings;
  options(input(form, "auto_voice"), state.voices, "Select a voice");
  for (const name of ["niche", "style", "timezone", "daily_limit", "drive_folder", "auto_voice"]) {
    input(form, name).value = config[name] || "";
  }
  for (const name of ["autopilot", "paused", "drive_auto", "stock_auto"]) input(form, name).checked = Boolean(config[name]);
  if (chosenFolder) {
    input(form, "drive_folder").value = chosenFolder;
    input(form, "drive_folder").focus();
    chosenFolder = undefined;
  }
  input(form, "times").value = config.times.join(", ");
  $("#streak").textContent = config.streak + " consecutive approvals. Autopilot unlocks at 10.";
  input(form, "autopilot").disabled = config.streak < 10;
  const platforms = state.accounts.filter(account => account.platform !== "drive");
  for (const account of platforms) $("#platform-options").append(
    check(account.platform, names[account.platform], config.platforms.includes(account.platform)));
  if (!platforms.length) $("#platform-options").append(link("Connect YouTube or Instagram", "#accounts"));
  async function save(values) {
    const result = await api("/api/settings", {...values, times: split(values.times, ","),
      daily_limit: Number(values.daily_limit), platforms: ["youtube", "instagram"].filter(name => values[name]),
      autopilot: Boolean(values.autopilot), paused: Boolean(values.paused),
      drive_auto: Boolean(values.drive_auto), stock_auto: Boolean(values.stock_auto)});
    return result.settings;
  }
  bindSubmit(form, async values => {
    await save(values);
    await refresh();
    notify("Settings saved.");
  });
  const styleButton = form.querySelector("[data-action=suggest-style]");
  styleButton.addEventListener("click", () => handle(styleButton, async () => {
    const result = await api("/api/style", {samples: split($("#style-examples").value, /\n\s*\n/)});
    if (!form.isConnected) return;
    input(form, "style").value = result.style;
    $("#style-examples").value = "";
    notify("Style suggested by " + result.provider + ". Review it and save to apply.");
  }));
  form.querySelector("[data-action=suggest-times]").addEventListener("click", () => {
    input(form, "times").value = "13:00, 19:30";
    notify("Generic starting times selected. Save them to apply.");
  });
  const pause = form.querySelector("[data-action=pause]");
  pause.addEventListener("click", () => handle(pause, async () => {
    await api("/api/pause", {});
    await refresh();
    notify("Publishing paused.");
  }));
  rows($("#quota-usage"), state.quota, item => {
    const entry = node("div", null, "row-header");
    entry.append(node("span", item.name), node("span", item.used + " / " + item.limit, "pill"));
    return entry;
  }, "No quota counters are available.");
  const requestButton = $("#load-access-requests");
  async function showAccessRequests() {
    const data = await api("/api/access-requests");
    const target = $("#access-requests");
    if (!target) return;
    rows(target, data.items, entry => {
      const row = node("article", null, "row");
      row.append(node("h3", entry.email), node("p", entry.niche), node("p", dateTime(entry.created), "muted"));
      row.append(control("Remove request", async () => {
        await api("/api/access-requests/" + entry.id + "/remove", {});
        await showAccessRequests();
      }));
      return row;
    }, data.open ? "No access requests yet." : "Access requests are disabled on this host.");
    if (data.open) target.prepend(link("Public access request form", "/signup"));
  }
  requestButton.addEventListener("click", () => handle(requestButton, showAccessRequests));
  $("#automation-status").textContent = state.automation || "No automation errors have been recorded.";
  if (state.events.length) {
    const log = node("ul");
    for (const event of state.events) log.append(node("li", dateTime(event.created) + " · " + event.message));
    $("#automation-status").after(log);
  }
}

api("/api/public-config").then(config => {
  $("#signup-link").hidden = !config.access_requests;
}).catch(() => {});

const pages = {overview, trends: discover, create: compose, drive, drafts() {
  rows($("#draft-list"), state.drafts.filter(draft => !draft.due && draft.media_state !== "deleted"), draftRow, "No drafts yet.");
}, calendar, posted: history, accounts: connections, settings: preferences};

function showPage() {
  if (!state) return;
  const requested = location.hash.slice(1);
  const page = Object.hasOwn(pages, requested) ? requested : "overview";
  if (playerUrl) {
    URL.revokeObjectURL(playerUrl);
    playerUrl = undefined;
  }
  content.replaceChildren($("#" + page + "-template").content.cloneNode(true));
  for (const anchor of $("#navigation").querySelectorAll("a")) {
    if (anchor.hash === "#" + page) anchor.setAttribute("aria-current", "page");
    else anchor.removeAttribute("aria-current");
  }
  pages[page]();
}

window.addEventListener("hashchange", showPage);
refresh().then(() => {
  const result = new URLSearchParams(location.search).get("connection");
  if (!result) return;
  historyReplace();
  const messages = {connected: "Account connected.", denied: "Account permission was denied.",
    failed: "Connection failed. Check the provider setup and grant the requested permissions.",
    "disconnect-first": "Disconnect the current account before connecting a different one."};
  notify(messages[result] || "Account connection unavailable.", result !== "connected");
}).catch(() => showLogin());

function historyReplace() {
  window.history.replaceState(null, "", "/#accounts");
  showPage();
}
setInterval(() => { if (state) health().catch(() => {}); }, 30000);
