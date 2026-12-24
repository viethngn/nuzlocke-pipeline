import { mount } from "svelte";
import "@fontsource/silkscreen/400.css";
import "@fontsource/silkscreen/700.css";
import "@fontsource/barlow-semi-condensed/500.css";
import "@fontsource/barlow-semi-condensed/700.css";
import App from "./App.svelte";

mount(App, { target: document.getElementById("app")! });
