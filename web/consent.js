"use strict";

// Works as /consent/{token} or /consent.html?token={token}
const token = new URLSearchParams(location.search).get("token") || location.pathname.split("/").filter(Boolean)[1] || "";
const api = `/api/v1/public/consent/${encodeURIComponent(token)}`;

safe(async () => {
  let c;
  try { c = await Rawi.get(api); } catch (e) {
    show("main", el("h1", {}, "Guardian consent"), el("p", {}, e.message)); return;
  }
  const decide = (decision) => async () => {
    const r = await Rawi.post(api, { decision });
    show("main", el("h1", {}, "Thank you"), el("p", {}, r.status === "approved"
      ? `You approved ${c.student_first_name}'s participation in Rawi.`
      : `You declined. ${c.student_first_name} won't be able to take part.`));
  };
  show("main",
    el("h1", {}, "Guardian consent · موافقة ولي الأمر"),
    el("p", {}, `Dear ${c.guardian_name},`),
    el("p", {}, `${c.student_first_name}${c.institution_name ? " (" + c.institution_name + ")" : ""} wants to join Rawi as a young creator. ` +
      "Rawi connects students with local Al Dhafra businesses to tell heritage stories. Story sessions with under-18s always " +
      "take place in public places with a named supervisor, contact details are hidden in messages, and you'll be told " +
      "when they accept a collaboration, schedule a story session or are approved to volunteer."),
    el("p", { class: "muted" }, `Relationship given: ${c.relationship}. This link expires ${c.expires_at ? new Date(c.expires_at).toLocaleString() : ""} and works once.`),
    button("I approve", decide("approve")), " ", button("I decline", decide("decline"), "secondary"));
})();
