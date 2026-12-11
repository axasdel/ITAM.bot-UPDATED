"use strict";

const telegram = window.Telegram?.WebApp;
const catalog = {
  design: ["UX/UI design", "Разберите пользовательский сценарий", "Соберите прототип", "Проверьте его на пользователях"],
  ml: ["Machine Learning", "Опишите задачу и данные", "Подготовьте признаки", "Сравните метрики моделей"],
  python: ["Основы Python", "Создайте переменные и выведите их", "Обработайте список в цикле", "Вынесите вычисление в функцию"],
  startup: ["Startup course", "Опишите проблему клиента", "Сформулируйте гипотезу продукта", "Подготовьте план проверки"],
  analytics: ["Data Analytics", "Проверьте качество данных", "Сгруппируйте наблюдения", "Оформите выводы по графику"],
  media: ["Digital Marketing", "Опишите целевую аудиторию", "Составьте контент-план", "Выберите метрики кампании"],
};
const tabs = [
  ["home", "⌂", "Главная"], ["courses", "◇", "Курсы"], ["events", "◷", "События"],
  ["teams", "♧", "Команды"], ["profile", "○", "Профиль"],
];
const content = document.querySelector("main");
const status = document.querySelector("#status");
const navigation = document.querySelector("#navigation");
let profile;
let view = "home";
let selected = "python";
let pending = false;
const history = [];

function syncViewport() {
  const root = document.documentElement;
  if (telegram?.viewportStableHeight > 0) {
    root.style.setProperty("--campus-height", `${telegram.viewportStableHeight}px`);
  }
  for (const edge of ["top", "bottom", "left", "right"]) {
    const inset = (telegram?.safeAreaInset?.[edge] || 0) +
      (telegram?.contentSafeAreaInset?.[edge] || 0);
    root.style.setProperty(`--campus-${edge}`, `${inset}px`);
  }
}

function navigate(next, course = "", back = false) {
  if (!profile || pending || (view === next && (!course || selected === course))) return;
  if (!back) {
    if (tabs.some(([key]) => key === next)) history.length = 0;
    else history.push([view, selected]);
  }
  view = next;
  selected = course || selected;
  notify();
  render();
  content.focus({preventScroll: true});
  content.scrollTop = 0;
}

function goBack() {
  if (pending || !history.length) return;
  const [previous, course] = history.pop();
  navigate(previous, course, true);
}

function escape(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function button(label, target, course = "", primary = false) {
  return `<button class="${primary ? "primary" : ""}" data-view="${target}" data-course="${course}">${label}</button>`;
}

function action(label, name, course = "", step = "") {
  return `<button class="primary" data-action="${name}" data-course="${course}" data-step="${step}">${label}</button>`;
}

function card(body, extra = "") {
  return `<section class="card ${extra}">${body}</section>`;
}

function heading(section, title, description = "") {
  return `<p class="eyebrow">${section}</p><h1>${title}</h1>${description ? `<p class="muted">${description}</p>` : ""}`;
}

function form(actionName, fields, label, attributes = "") {
  return `<form data-action="${actionName}" ${attributes}>${fields}<button class="primary">${label}</button></form>`;
}

function textArea(label, name = "body", limit = 3000) {
  return `<label>${label}<textarea name="${name}" required maxlength="${limit}"></textarea></label>`;
}

function courseTitle(id) {
  return catalog[id]?.[0] ?? "Базовая тема";
}

function render() {
  const course = catalog[selected];
  const progress = profile.courses[selected];
  const submission = profile.submissions.find(work => work.course === selected);
  const current = Object.hasOwn(catalog, profile.theme) ? profile.theme : Object.keys(profile.courses)[0];
  document.documentElement.dataset.theme = profile.theme;
  const parent = {course: "courses", lesson: "courses", assignment: "courses", themes: "profile", grades: "profile", curator: "profile", hackathon: "events", newTeam: "teams"};
  navigation.innerHTML = tabs.map(([key, icon, label]) => (
    `<button data-view="${key}" ${key === (parent[view] || view) ? 'aria-current="page"' : ""}><span aria-hidden="true">${icon}</span>${label}</button>`
  )).join("");
  const visible = {
    home: () => heading("Моё расписание", "Ближайшие события") +
      card(`<p class="eyebrow">Учебный трек</p><strong>${current ? courseTitle(current) : "Выберите курс"}</strong>${current ? button("Открыть курс", "course", current, true) : button("Каталог курсов", "courses", "", true)}`, "cover") +
      card(`<p class="eyebrow">Кампус</p><h2>Campus Hack</h2>${button("О мероприятии", "hackathon")}`) +
      profile.announcements.map(body => card(`<h2>Объявление куратора</h2><pre>${escape(body)}</pre>`)).join(""),
    courses: () => heading("Образовательная программа", "Курсы") +
      Object.keys(catalog).map(id => card(`<div class="row"><div><h2>${courseTitle(id)}</h2><small>${Object.hasOwn(profile.courses, id) ? `${profile.courses[id]} из 3 уроков` : "Доступен для записи"}</small></div>${button("Открыть", "course", id)}</div>`)).join(""),
    course: () => heading("Образовательный курс", course[0]) +
      (progress === undefined
        ? card(`<p>После записи откроются уроки и оформление курса.</p>${action("Записаться", "enroll", selected)}`)
        : card(`<p class="eyebrow">Ваш прогресс</p><div class="score">${Math.round(progress / 3 * 100)}%</div><progress max="3" value="${progress}" aria-label="Прогресс курса"></progress>${progress < 3 ? button("Продолжить обучение", "lesson", selected, true) : button("Итоговое задание", "assignment", selected, true)}`)) +
      `<h2>Модули курса</h2>` + course.slice(1).map((title, index) => card(`<p>${index + 1}. ${title}${progress > index ? " ✓" : ""}</p>`)).join(""),
    lesson: () => progress < 3
      ? heading(`Урок ${progress + 1} из 3`, course[progress + 1], course[0]) +
        card(`<p>Выполните упражнение на собственном примере. Запишите исходные данные, шаги и результат. Используйте эти заметки в итоговой работе.</p>${action("Отметить урок пройденным", "lesson", selected, progress + 1)}`)
      : button("Перейти к заданию", "assignment", selected, true),
    assignment: () => heading(course[0], "Итоговое задание") +
      card(`<p>Соберите результаты трёх упражнений. Опишите, что вы сделали, и приложите ссылку на работу, если она есть.</p>
        ${submission ? `<h2>${submission.grade === null ? "Работа отправлена" : `Оценка ${submission.grade} / 100`}</h2><pre>${escape(submission.feedback || submission.body)}</pre>` : ""}
        ${!submission || submission.grade === null ? form("submit", textArea("Ответ"), "Отправить на проверку") : ""}`),
    events: () => heading("Кампус", "Мероприятия") +
      card(`<p class="eyebrow">Хакатон</p><strong>Campus Hack</strong>${button("Подробнее", "hackathon", "", true)}`, "cover"),
    hackathon: () => heading("Мероприятие", "Campus Hack") +
      card(`<h2>Командный хакатон</h2><p>Соберите команду и предложите проект для кампуса.</p>${profile.registered ? '<p class="accent">Вы зарегистрированы</p>' : action("Зарегистрироваться", "register")}${button("Найти команду", "teams", "", true)}`),
    teams: () => heading("Team Finder", "Найди команду") +
      (profile.registered ? button("Создать команду", "newTeam", "", true) : button("Регистрация на хакатон", "hackathon")) +
      (profile.teams.length ? profile.teams.map(team => card(`<h2>${escape(team.name)}</h2><p>${escape(team.description)}</p><small>Капитан · ${escape(team.captain)}</small>${
        team.applied ? "<p>Заявка отправлена</p>" : profile.registered && team.owner !== profile.id
          ? `<button class="primary" data-action="apply" data-team="${team.id}">Подать заявку</button>` : ""
      }${team.applicants?.length ? `<h2>Заявки</h2><ul>${team.applicants.map(name => `<li>${escape(name)}</li>`).join("")}</ul>` : ""}`)).join("") : card("<p>Команд пока нет.</p>")),
    newTeam: () => heading("Team Finder", "Создай команду") +
      card(form("team", '<label>Название<input name="name" required maxlength="60"></label>' + textArea("Описание проекта и кого ищете", "description", 500), "Опубликовать команду")),
    profile: () => heading(
      "Личный кабинет",
      `${profile.photo_url ? `<img class="profile-avatar" src="${escape(profile.photo_url)}" alt="" referrerpolicy="no-referrer">` : ""}${escape(profile.name)}`,
      profile.username ? `@${escape(profile.username)}` : ""
    ) +
      card(`<p class="eyebrow">Учёба</p><h2>Курсов в профиле · ${Object.keys(profile.courses).length}</h2>${button("Успеваемость и достижения", "grades", "", true)}`) +
      card(`<h2>Оформление</h2><p>${courseTitle(profile.theme)}</p>${button("Выбрать тему", "themes")}`) +
      (profile.curator ? card(button("Кабинет куратора", "curator", "", true)) : ""),
    themes: () => heading("Персонализация по курсам", "Оформление приложения", "Тема открывается после записи на соответствующий курс.") +
      ["base", ...Object.keys(catalog)].map(id => `<section class="card" data-theme="${id}"><div class="row"><h2>${courseTitle(id)}</h2>${
        profile.theme === id ? "<small>Выбрана</small>" : id === "base" || Object.hasOwn(profile.courses, id)
          ? `<button data-action="theme" data-course="${id}">Применить</button>` : button("Открыть курс", "course", id)
      }</div></section>`).join(""),
    grades: () => heading("Личный кабинет", "Успеваемость") +
      (Object.keys(profile.courses).length ? Object.entries(profile.courses).map(([id, count]) => {
        const work = profile.submissions.find(item => item.course === id);
        return card(`<h2>${courseTitle(id)}</h2><p>${count} из 3 уроков</p>${work?.grade != null ? `<p class="accent">${work.grade} / 100</p><p>${escape(work.feedback)}</p>` : ""}${
          work?.grade >= 60 ? `<p class="eyebrow">Сертификат Campus</p><p>${escape(profile.name)} · ${courseTitle(id)}</p>` : ""
        }`);
      }).join("") : card("<p>Запишитесь на курс, чтобы видеть прогресс.</p>")),
    curator: () => heading("Кабинет куратора", "Рабочий кабинет") +
      card(`<h2>Объявление студентам</h2>${form("announce", textArea("Сообщение", "body", 2000), "Опубликовать в Campus")}`) +
      `<h2>Студенты и проверка работ</h2>` +
      (profile.students.length ? profile.students.map(item => card(`<h2>${escape(item.name)}</h2><p>${courseTitle(item.course)} · ${item.progress} из 3</p>${
        item.body ? `<pre>${escape(item.body)}</pre>${form("grade",
          `<label>Оценка<input type="number" name="grade" min="0" max="100" required value="${item.grade ?? ""}"></label>` + textArea("Комментарий", "feedback", 2000),
          "Сохранить оценку", `data-student="${escape(item.student)}" data-course="${item.course}"`)}` : "<small>Работа ещё не отправлена</small>"
      }`)).join("") : card("<p>Записей на курсы пока нет.</p>")),
  };
  content.innerHTML = visible[view]();
  if (history.length) telegram?.BackButton?.show();
  else telegram?.BackButton?.hide();
}

function notify(message = "") {
  status.textContent = message;
  status.hidden = !message;
}

async function request(data = {}) {
  if (pending) return;
  pending = true;
  notify();
  try {
    const response = await fetch("/api", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Telegram-Init-Data": telegram?.initData || ""},
      body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Запрос не выполнен.");
    profile = result;
    if (data.action === "lesson") {
      view = "course";
      if (history.at(-1)?.[0] === "course") history.pop();
    }
    if (data.action === "team") {
      view = "teams";
      history.length = 0;
    }
    render();
    if (data.action) notify("Сохранено");
  } catch (error) {
    if (!profile) content.innerHTML = heading("ITAM.Bot", "Campus");
    notify(error.message);
  } finally {
    pending = false;
  }
}

document.addEventListener("click", event => {
  const target = event.target.closest("button");
  if (!target || !profile || pending) return;
  if (target.dataset.view) {
    navigate(target.dataset.view, target.dataset.course);
  }
  if (target.dataset.action) {
    request({action: target.dataset.action, course: target.dataset.course, step: Number(target.dataset.step), team: Number(target.dataset.team)});
  }
});

document.addEventListener("submit", event => {
  event.preventDefault();
  const form = event.target;
  const values = Object.fromEntries(new FormData(form));
  if ("grade" in values) values.grade = Number(values.grade);
  request({...values, action: form.dataset.action, course: form.dataset.course || selected, student: form.dataset.student});
});

telegram?.onEvent("viewportChanged", syncViewport);
if (telegram?.isVersionAtLeast("8.0")) {
  telegram.onEvent("safeAreaChanged", syncViewport);
  telegram.onEvent("contentSafeAreaChanged", syncViewport);
}
telegram?.BackButton?.onClick(goBack);
telegram?.expand();
syncViewport();
telegram?.ready();
request();
