import "@testing-library/jest-dom/vitest";

// jsdom ne dessine pas : les nuées du cockpit se taisent au lieu de remplir le journal des tests d'erreurs « Not implemented ».
if (typeof HTMLCanvasElement !== "undefined") HTMLCanvasElement.prototype.getContext = () => null;
