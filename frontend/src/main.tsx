import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./lib/auth";
import { MusicProvider } from "./lib/music";
import { PlayerProvider } from "./lib/player";
import { QueueingProvider } from "./lib/queueing";
import { ToastProvider } from "./lib/toast";
import "@fontsource-variable/archivo/wdth.css";
import "./styles/design-system.css";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: true, staleTime: 2000 } },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <ToastProvider>
            <PlayerProvider>
              <MusicProvider>
                <QueueingProvider>
                  <App />
                </QueueingProvider>
              </MusicProvider>
            </PlayerProvider>
          </ToastProvider>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
