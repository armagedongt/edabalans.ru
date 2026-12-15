(() => {
  const id = (value) => document.getElementById(value);
  const api = "/admin/messaging-api/editor-pilot";
  const url = id("post-url");
  const chainSelect = id("chain-select");
  const chainForm = id("chain-form");
  const chainFeed = id("chain-feed");
  const wideEditor = matchMedia("(min-width: 900px)");
  chainFeed.open = wideEditor.matches;
  wideEditor.addEventListener("change", () => { chainFeed.open = wideEditor.matches; });
  chainFeed.ontoggle = () => {
    chainFeed.querySelector("summary").textContent = chainFeed.open ? "Свернуть воронку" : "Показать воронку";
  };
  const channelPosts = id("channel-posts");
  const channelPostList = id("channel-post-list");
  const locationParams = new URLSearchParams(location.search);
  let chain = locationParams.get("chain") || "pilot";
  let step = locationParams.get("step") || "1";
  let state, draft, pending = false, originals = [];
  let channelPostSignature;
  let channelPostRequest = 0;

  const show = (message) => { id("status").textContent = message; };

  async function request(path, method = "GET", dataToSend) {
    const response = await fetch(api + path, {
      method,
      ...(dataToSend ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(dataToSend) } : {}),
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map(issue => issue.msg || issue).join(" ") : data.detail;
      throw new Error(detail || "Ошибка сервера");
    }
    return data;
  }

  function display(result) {
    id("previews").hidden = !Object.keys(result?.variants || {}).length;
    id("choose-media").hidden = !result?.needs_originals && originals.length === 0;
    id("media-order").hidden = !originals.length;
    id("media-order").replaceChildren(...originals.map((file, index) => {
      const row = document.createElement("li");
      row.textContent = file.name;
      for (const [direction, label, icon] of [[-1, "Выше", "↑"], [1, "Ниже", "↓"]]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = icon;
        button.setAttribute("aria-label", label + " — " + file.name);
        button.disabled = index + direction < 0 || index + direction >= originals.length;
        button.onclick = () => run(async () => {
          const next = index + direction;
          [originals[index], originals[next]] = [originals[next], originals[index]];
          await pull();
        });
        row.append(button);
      }
      return row;
    }));
    for (const platform of ["telegram", "max"]) {
      // The server emits escaped text, restricted HTML tags and URLs.
      id(platform).innerHTML = result?.variants?.[platform] ?? "—";
      id(platform + "-media").replaceChildren(...(result?.media || []).map((file, index) => {
        const isVideo = file.kind === "video" || file.kind === "video_note";
        const asset = document.createElement(isVideo ? "video" : "img");
        asset.src = api + "/media/" + encodeURIComponent(file.key);
        if (isVideo) {
          asset.controls = true;
          asset.preload = "metadata";
          asset.setAttribute("aria-label", "Видео " + (index + 1));
        } else {
          asset.alt = "Фото " + (index + 1);
          asset.loading = "lazy";
        }
        return asset;
      }));
      id(platform).querySelectorAll("a").forEach(link => { link.target = "_blank"; link.rel = "noopener noreferrer"; });
    }
    const errors = result?.errors || [];
    id("errors").replaceChildren(...errors.map(text => {
      const row = document.createElement("li"); row.textContent = text; return row;
    }));
    id("errors").hidden = !errors.length;
    id("copy").hidden = !errors.length;
  }

  function syncControls() {
    id("preview").disabled = pending || !state || !url.value.trim();
    id("apply").disabled = pending || !draft || Boolean(draft.errors.length);
    id("rollback").hidden = step === "0";
    id("rollback").disabled = pending || !state?.can_rollback;
    id("post-name").hidden = step !== "0";
    id("apply").textContent = step === "0" ? "Добавить в цепочку" : "Применить";
    id("add-post").hidden = step === "0" || !state?.can_append;
    for (const key of ["new-chain", "edit-chain", "add-post", "choose-media", "chain-select", "refresh-posts"]) {
      id(key).disabled = pending || !state;
    }
  }

  function renderHeader() {
    chainSelect.replaceChildren(...state.chains.map(item => new Option(item.name, item.code)));
    chainSelect.value = chain;
    const steps = id("steps");
    steps.replaceChildren(...state.steps.map(item => {
      const slot = document.createElement("div");
      slot.className = "step-slot";
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.step = item.position;
      button.dataset.ready = String(item.ready);
      button.setAttribute("aria-pressed", String(String(item.position) === step));
      const title = document.createElement("span");
      title.className = "step-title";
      title.textContent = item.position + ". " + item.name;
      const excerpt = document.createElement("span");
      excerpt.className = "step-excerpt";
      excerpt.textContent = item.excerpt || (item.ready ? "Вложение" : "Пост ещё не добавлен");
      button.append(title, excerpt);
      button.onclick = () => run(async () => {
        if (step !== String(item.position)) await load(chain, String(item.position));
        if (!wideEditor.matches) {
          chainFeed.open = false;
          url.focus();
        }
      });
      slot.append(button);
      if (String(item.position) === step) {
        const edit = id("step-edit-template").content.firstElementChild.cloneNode(true);
        edit.onclick = () => editStep(slot, item);
        slot.append(edit);
      }
      return slot;
    }));
    steps.hidden = !state.steps.length;
  }

  function editStep(slot, item) {
    if (pending) return;
    const form = id("step-rename-template").content.firstElementChild.cloneNode(true);
    const field = form.querySelector("input");
    const restore = () => {
      renderHeader();
      id("steps").querySelector('[aria-pressed="true"] + button')?.focus();
    };
    form.querySelector('[type="button"]').onclick = restore;
    form.onkeydown = (event) => {
      if (event.key === "Escape") { event.preventDefault(); restore(); }
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      run(async () => {
        const result = await request("/name?" + new URLSearchParams({ chain, step }), "PUT", { name: field.value });
        item.name = result.name;
        restore();
      });
    };
    slot.replaceChildren(form);
    field.value = item.name;
    field.focus();
    field.select();
  }

  function stateQuery(selectedChain, selectedStep) {
    return "?" + new URLSearchParams({ chain: selectedChain, step: selectedStep });
  }

  function renderChannelPosts(posts) {
    const signature = JSON.stringify(posts);
    if (signature === channelPostSignature) return;
    channelPostSignature = signature;
    const focusedUrl = document.activeElement?.dataset.postUrl;
    let restoreFocus;
    channelPostList.replaceChildren(...posts.map(post => {
      const row = document.createElement("li");
      const button = document.createElement("button");
      const number = document.createElement("strong");
      const title = document.createElement("span");
      button.type = "button";
      button.dataset.postUrl = post.url;
      if (post.url === focusedUrl) restoreFocus = button;
      number.textContent = "№" + post.message_id;
      title.textContent = post.text;
      button.append(number, title);
      button.onclick = () => run(async () => {
        if (url.value !== post.url) originals = [];
        url.value = post.url;
        channelPosts.open = false;
        url.focus();
        await pull();
      });
      row.append(button);
      return row;
    }));
    if (!posts.length) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = "Бот ещё не получил ни одного поста.";
      channelPostList.append(empty);
    }
    if (focusedUrl) (restoreFocus || channelPosts.querySelector("summary")).focus();
  }

  async function refreshChannelPosts(onlyWhenOpen) {
    if (!state || (onlyWhenOpen && !channelPosts.open)) return;
    const requestId = ++channelPostRequest;
    const latest = await request(stateQuery(chain, step));
    if (requestId === channelPostRequest && (!onlyWhenOpen || channelPosts.open)) renderChannelPosts(latest.posts);
  }

  channelPosts.ontoggle = () => {
    if (pending) return;
    refreshChannelPosts(true).catch(error => { if (channelPosts.open) show(error.message); });
  };
  id("refresh-posts").onclick = () => run(async () => {
    await refreshChannelPosts(false);
    show("Посты обновлены");
  });
  channelPosts.onkeydown = (event) => {
    if (event.key === "Escape" && channelPosts.open) {
      channelPosts.open = false;
      channelPosts.querySelector("summary").focus();
    }
  };

  async function load(selectedChain, selectedStep, selectFirst = false) {
    let next = await request(stateQuery(selectedChain, selectedStep));
    if (selectFirst && next.steps.length) {
      selectedStep = String(next.steps[0].position);
      next = await request(stateQuery(selectedChain, selectedStep));
    }
    state = next;
    chain = selectedChain;
    step = selectedStep;
    draft = null;
    originals = [];
    chainForm.hidden = true;
    history.replaceState(null, "", stateQuery(chain, step));
    renderHeader();
    id("post-name").value = "";
    url.value = state.source_url || "";
    channelPosts.open = false;
    channelPosts.hidden = false;
    renderChannelPosts(state.posts);
    display(state.active);
    show("");
  }

  async function run(handler) {
    if (pending) return;
    pending = true;
    syncControls();
    try { await handler(); } catch (error) {
      chainSelect.value = chain;
      show(error.message);
    } finally {
      pending = false;
      syncControls();
    }
  }

  chainSelect.onchange = () => run(() => load(chainSelect.value, "0", true));
  id("add-post").onclick = () => run(async () => {
    await load(chain, "0");
    url.focus();
  });
  function openChainForm(mode) {
    chainForm.dataset.mode = mode;
    const field = id("chain-name");
    field.value = mode === "rename" ? chainSelect.selectedOptions[0].textContent : "";
    chainFeed.open = true;
    chainForm.hidden = false;
    field.focus();
    field.select();
  }
  id("edit-chain").onclick = () => openChainForm("rename");
  id("new-chain").onclick = () => openChainForm("new");
  id("cancel-chain").onclick = () => { chainForm.hidden = true; };
  chainForm.onkeydown = (event) => {
    if (event.key === "Escape") { event.preventDefault(); chainForm.hidden = true; }
  };
  chainForm.onsubmit = (event) => {
    event.preventDefault();
    run(async () => {
      const name = id("chain-name").value;
      if (chainForm.dataset.mode === "new") {
        const created = await request("/chains", "POST", { name });
        await load(created.code, "0");
        url.focus();
      } else {
        const renamed = await request("/chains/" + encodeURIComponent(chain), "PUT", { name });
        state.chains.find(item => item.code === chain).name = renamed.name;
        chainForm.hidden = true;
        renderHeader();
      }
    });
  };

  url.oninput = () => {
    originals = [];
    draft = null;
    display(state?.active);
    show("");
    syncControls();
  };

  function includeOriginals(params) {
    originals.forEach(file => params.append("media_key", file.key));
    return params;
  }

  async function pull() {
    const source = url.value.trim();
    draft = null;
    display(state.active);
    const result = await request("/preview-link?" + includeOriginals(new URLSearchParams({ url: source })));
    if (source !== url.value.trim()) return;
    draft = result;
    display(draft);
    show("");
  }

  id("source").onsubmit = (event) => {
    event.preventDefault();
    run(pull);
  };
  id("choose-media").onclick = () => id("media-files").click();
  id("media-files").onchange = () => run(async () => {
    const input = id("media-files");
    const files = [...input.files];
    input.value = "";
    if (!files.length) return;
    const source = url.value.trim();
    const form = new FormData();
    files.forEach(file => form.append("files", file));
    show("Загружаем файлы…");
    const response = await fetch(api + "/media", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Не удалось загрузить файлы.");
    if (source !== url.value.trim()) return;
    originals = data.keys.map((key, index) => ({ key, name: files[index].name }));
    await pull();
  });
  id("copy").onclick = () => run(async () => {
    const text = ["Редактор ботов. Пост Telegram " + draft.message_id, ...draft.errors].join("\n");
    await navigator.clipboard.writeText(text);
    show("Задача скопирована");
  });
  id("apply").onclick = () => run(async () => {
    if (!draft || draft.errors.length) return;
    const result = await request("?" + includeOriginals(new URLSearchParams({
      chain, step, revision: state.revision, message_id: draft.message_id, source_revision: draft.source_revision,
      public_post: draft.public_post, name: id("post-name").value.trim(),
    })), "PUT");
    await load(chain, String(result.position));
    show("Пост сохранён");
  });
  id("rollback").onclick = () => run(async () => {
    await request(stateQuery(chain, step) + "&revision=" + state.revision, "PUT");
    await load(chain, step);
  });

  run(async () => {
    try { await load(chain, step); }
    catch (error) {
      if (chain === "pilot" && step === "1") throw error;
      await load("pilot", "1");
    }
  });
})();
