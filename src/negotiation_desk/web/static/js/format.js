const EUROS = new Intl.NumberFormat("en-IE", { style: "currency", currency: "EUR", trailingZeroDisplay: "stripIfInteger" });
const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export const euros = (cents) => EUROS.format(cents / 100);
export const count = (n) => n.toLocaleString("en-IE");
export const percent = (share) => `${Math.round(share * 100)}%`;
export const day = (iso) => DAY.format(new Date(`${iso}T00:00:00Z`));
export const plural = (n, word) => `${count(n)} ${word}${n === 1 ? "" : "s"}`;
export const termsText = (t) =>
  `${euros(t.unit_price)} each, ${plural(t.delivery_days, "day")}, ${t.warranty_months} months warranty, pay in ${t.payment_days} days`;
