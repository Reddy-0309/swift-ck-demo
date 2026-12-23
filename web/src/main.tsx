import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { Providers } from "./app/Providers";
import { routes } from "./app/routes";
import "./design/app.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing");
const router = createBrowserRouter(routes);
createRoot(root).render(
  <StrictMode>
    <Providers>
      <RouterProvider router={router} />
    </Providers>
  </StrictMode>,
);
