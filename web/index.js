"use strict";

const PORTAL = { organiser: "/organiser.html", business: "/business.html", student: "/creator.html" };
const go = (user) => { location.href = PORTAL[user.role]; };
const link = (text, onclick) => el("a", { href: "#", onclick: (e) => { e.preventDefault(); onclick(); } }, text);

function loginView() {
  show("auth",
    el("h2", {}, "Welcome back"),
    el("p", { class: "muted" }, "Log in to your Rawi account."),
    form([["email", "Email", "email"], ["password", "Password", "password"]], "Log in",
      async (d) => go(await Rawi.login(d.email, d.password))),
    el("p", { class: "switch" }, "New to Rawi? ", link("Create an account", chooseView)));
}

function chooseView() {
  const option = (title, desc, onclick) =>
    el("button", { type: "button", class: "role-option", onclick }, el("strong", {}, title), el("span", {}, desc));
  show("auth",
    el("h2", {}, "Create an account"),
    el("p", { class: "muted" }, "Who are you signing up as?"),
    el("div", { class: "role-options" },
      option("Business", "A farm, shop, craft or local experience", businessView),
      option("Student", "A young creator looking for gigs and volunteering", studentView)),
    el("p", { class: "switch" }, "Already have an account? ", link("Log in", loginView)));
}

function signupShell(title, f) {
  show("auth",
    el("p", { class: "back" }, link("← Back", chooseView)),
    el("h2", {}, title),
    f,
    el("p", { class: "switch" }, "Already have an account? ", link("Log in", loginView)));
}

function businessView() {
  signupShell("Register your business", form([
    ["name_en", "Business name (English)"], ["name_ar", "Business name (Arabic)"],
    ["category", "Category", "select", ["farm", "date_grower", "food", "crafts", "family_business", "tour_guide", "experience", "other"]],
    ["email", "Email", "email"], ["phone", "Phone"], ["password", "Password (8+ characters)", "password"],
  ], "Create business account", async (d) => {
    go(await Rawi.register({ email: d.email, password: d.password, phone: d.phone, role: "business",
      business: { name_en: d.name_en, name_ar: d.name_ar, category: d.category } }));
  }));
}

function studentView() {
  signupShell("Join as a student", form([
    ["full_name", "Full name"], ["date_of_birth", "Date of birth", "date"],
    ["education_level", "Education", "select", ["school", "university"]],
    ["email", "Email", "email"], ["phone", "Phone"], ["password", "Password (8+ characters)", "password"],
  ], "Create student account", async (d) => {
    go(await Rawi.register({ email: d.email, password: d.password, phone: d.phone, role: "student",
      student: { full_name: d.full_name, date_of_birth: d.date_of_birth, education_level: d.education_level } }));
  }));
}

loginView();

// Already logged in? Go straight to the portal.
Rawi.refresh().then((ok) => { if (ok) go(Rawi.me()); });
