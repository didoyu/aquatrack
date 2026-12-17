import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App.jsx";
import { initTheme } from "./utils/theme.js";
import "./index.css";

initTheme();
createRoot(document.getElementById("root")).render(<BrowserRouter><App /></BrowserRouter>);
