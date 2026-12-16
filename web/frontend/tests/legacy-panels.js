// Reveal the legacy panels before the graph measures its canvas and on reload.
export async function showLegacyPanels(page) {
  await page.addInitScript(() => {
    function install() {
      if (!document.head) return false;
      const style = document.createElement("style");
      style.textContent = `
        body :is(#workflow, #rfq-review, #rfq-job-review),
        body .workspace-bar a:is([href="#workflow"], [href="#rfq-review"]),
        body #maintenance > :not(summary, #files) { display: revert !important; }
      `;
      document.head.append(style);
      return true;
    }
    if (!install()) {
      const observer = new MutationObserver(() => {
        if (install()) observer.disconnect();
      });
      observer.observe(document, {childList: true, subtree: true});
    }
  });
}
