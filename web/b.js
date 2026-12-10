"use strict";

// Works as /b/{id} or /b.html?id={id}
const bizId = new URLSearchParams(location.search).get("id") || location.pathname.split("/").filter(Boolean)[1];

safe(async () => {
  const data = await Rawi.get(`/api/v1/public/businesses/${encodeURIComponent(bizId)}`);
  const b = data.business;
  const qty = {};
  const products = table(data.products, ["name_en", "name_ar", "price_aed", "unit"], (p) => {
    const input = el("input", { type: "number", min: 0, max: 100, value: 0, onchange: (e) => { qty[p.id] = Number(e.target.value); } });
    return [input];
  });
  const result = el("div");
  const orderForm = form([["customer_name", "Your name"], ["customer_phone", "Your phone"],
                          ["channel", "How", "select", ["whatsapp", "pickup", "in_person"]], ["creator_code", "Creator code (optional)"]],
    "Place order", async (d) => {
      const items = Object.entries(qty).filter(([, q]) => q > 0).map(([product_id, q]) => ({ product_id, qty: q }));
      if (!items.length) throw new Error("Choose at least one product.");
      const r = await Rawi.post(`/api/v1/public/businesses/${encodeURIComponent(bizId)}/orders`, { ...d, items });
      result.replaceChildren(el("div", { class: "card" }, el("p", {}, `Order ${r.reference} · total ${r.total_aed} AED`),
        r.whatsapp_url ? el("a", { href: r.whatsapp_url, target: "_blank", rel: "noopener noreferrer" }, "Send it on WhatsApp") : null));
    });
  show("main",
    el("h1", {}, b.name_en || "", b.name_en && b.name_ar ? " · " : "", b.name_ar || ""),
    b.logo_url ? el("img", { src: b.logo_url, alt: "logo", width: 96 }) : null,
    el("p", {}, b.story_en || ""), el("p", { dir: "rtl" }, b.story_ar || ""),
    el("p", { class: "muted" }, `${b.category} · ${b.area || ""} · ${b.welcomes_visitors ? "Welcomes visitors" : ""}`),
    el("h2", {}, "Products"), products, el("h2", {}, "Order"), orderForm, result,
    el("h2", {}, "Stories by young creators"),
    table(data.content_posts.map((p) => ({ creator: p.creator_first_name, platform: p.platform, url: p.url, caption: p.caption_en || p.caption_ar })),
      ["creator", "platform", "url", "caption"]));
})();
