window.BB = window.BB || {};

const cartoApiKeyUrl = new URL("CARTO-API-KEY", document.currentScript.src);

BB.api = {
  async getCartoApiKey() {
    const response = await fetch(cartoApiKeyUrl);
    if (!response.ok) {
      throw new Error(`Key file request failed with status ${response.status}`);
    }

    const apiKey = (await response.text()).trim();
    if (!apiKey) {
      throw new Error("Key file is empty");
    }
    return apiKey;
  },
};
