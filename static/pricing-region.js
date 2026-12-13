(function (root, factory) {
  var region = factory();
  if (typeof module === "object" && module.exports) module.exports = region;
  if (root) root.EnnoicPricingRegion = region;
})(typeof window !== "undefined" ? window : globalThis, function () {
  function isIndiaPricing(selectedCurrency, preview) {
    var data = preview && preview.data;
    var currency = data && data.currencyCode;
    var address = data && (data.address || (data.details && data.details.address));
    var country = address && address.countryCode;

    // Paddle only offers UPI for INR checkouts with an Indian address. Until a
    // preview arrives, the selected INR region is a useful disclosure fallback.
    if (country && String(country).toUpperCase() !== "IN") return false;
    return String(currency || selectedCurrency || "").toUpperCase() === "INR";
  }

  function displayPrice(preview) {
    var data = preview && preview.data;
    var details = data && data.details;
    var line = details && details.lineItems && details.lineItems[0];
    if (!line) return null;
    var address = data.address || details.address || {};
    var country = String(address.countryCode || "").toUpperCase();
    var totals = line.formattedTotals || line.formattedUnitTotals || {};
    var mode = line.price && line.price.taxMode;
    var exclusive = mode === "external" || (mode !== "internal" && country === "US");
    // Never add a second price table or calculate tax locally. All amounts are
    // Paddle's authoritative preview values, including regional overrides.
    var amount = exclusive && country !== "IN" ? totals.subtotal : totals.total;
    if (!amount) return null;
    return { amount: amount, taxLabel: country === "IN" ? "Including GST"
      : exclusive ? "+ applicable taxes" : "Including estimated taxes",
    };
  }
  function quantityLocked(preview) {
    var line = preview && preview.data && preview.data.details && preview.data.details.lineItems;
    var quantity = line && line.length === 1 && line[0].price && line[0].price.quantity;
    return Boolean(quantity && quantity.minimum === 1 && quantity.maximum === 1);
  }
  return { isIndiaPricing: isIndiaPricing, displayPrice: displayPrice, quantityLocked: quantityLocked };
});
