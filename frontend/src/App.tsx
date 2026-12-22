import { Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { Skeleton } from "./components/ui";
import { useAuth } from "./lib/auth";
import { useMe } from "./lib/hooks";
import { lazyPage } from "./lib/lazyPage";
import Album from "./pages/Album";
import Artist from "./pages/Artist";
import Discover from "./pages/Discover";
import ForYou from "./pages/ForYou";
import { LibraryAlbum, LibraryAlbums, LibraryArtist, LibraryArtists } from "./pages/LibraryBrowse";
import Login from "./pages/Login";
import PlaylistDetail from "./pages/PlaylistDetail";
import Owned from "./pages/Owned";
import Playlists from "./pages/Playlists";
import Queue from "./pages/Queue";
import Releases from "./pages/Releases";

const Account = lazyPage(() => import("./pages/Account"), (m) => m.default);
const Help = lazyPage(() => import("./pages/Help"), (m) => m.default);
const Inbox = lazyPage(() => import("./pages/Inbox"), (m) => m.default);
const Settings = lazyPage(() => import("./pages/Settings"), (m) => m.default);
const Me = lazyPage(() => import("./pages/Me"), (m) => m.default);
const Wrapped = lazyPage(() => import("./pages/Wrapped"), (m) => m.default);
const server = () => import("./pages/ServerLibrary");
const ServerAlbumPage = lazyPage(server, (m) => m.ServerAlbumPage);
const ServerGenre = lazyPage(server, (m) => m.ServerGenre);
const ServerGenres = lazyPage(server, (m) => m.ServerGenres);
const ServerPlaylistPage = lazyPage(server, (m) => m.ServerPlaylistPage);
const ServerPlaylists = lazyPage(server, (m) => m.ServerPlaylists);
const ServerShares = lazyPage(server, (m) => m.ServerShares);
const ServerShelves = lazyPage(server, (m) => m.ServerShelves);
const ServerStarred = lazyPage(server, (m) => m.ServerStarred);
const ServerStations = lazyPage(server, (m) => m.ServerStations);

export default function App() {
  const { authed } = useAuth();
  if (!authed) return <Login />;
  return <Authed />;
}

function Authed() {
  const me = useMe();
  const isAdmin = !me.data || me.data.user.role === "admin";
  return (
    <Layout>
      <Suspense fallback={<Skeleton rows={6} />}>
      <Routes>
        <Route path="/" element={<ForYou />} />
        <Route path="/discover" element={<Discover />} />
        <Route path="/for-you" element={<Navigate to="/" replace />} />
        <Route path="/artist/:id" element={<Artist />} />
        <Route path="/album/:id" element={<Album />} />
        <Route path="/queue" element={<Queue />} />
        <Route path="/releases" element={<Releases />} />
        <Route path="/inbox" element={<Inbox />} />
        <Route path="/inbox/:id" element={<Inbox />} />
        <Route path="/library/artists" element={<LibraryArtists />} />
        <Route path="/library/artists/:name" element={<LibraryArtist />} />
        <Route path="/library/albums" element={<LibraryAlbums />} />
        <Route path="/library/albums/:artist/:album" element={<LibraryAlbum />} />
        <Route path="/library/server" element={<ServerShelves />} />
        <Route path="/library/server/albums/:id" element={<ServerAlbumPage />} />
        <Route path="/library/server/starred" element={<ServerStarred />} />
        <Route path="/library/server/genres" element={<ServerGenres />} />
        <Route path="/library/server/genres/:name" element={<ServerGenre />} />
        <Route path="/library/server/playlists" element={<ServerPlaylists />} />
        <Route path="/library/server/playlists/:id" element={<ServerPlaylistPage />} />
        <Route path="/library/server/radio" element={<ServerStations />} />
        <Route path="/library/server/shares" element={<ServerShares />} />
        <Route path="/playlists" element={<Playlists />} />
        <Route path="/playlists/owned" element={<Owned />} />
        <Route path="/playlists/:id" element={<PlaylistDetail />} />
        <Route path="/me" element={<Me />} />
        <Route path="/me/:start" element={<Me />} />
        <Route path="/wrapped" element={<Wrapped />} />
        <Route path="/wrapped/:year" element={<Wrapped />} />
        <Route path="/wrapped/:year/story" element={<Wrapped />} />
        <Route path="/help" element={<Help />} />
        <Route path="/account" element={<Account />} />
        <Route path="/settings" element={isAdmin ? <Settings /> : <Navigate to="/" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </Suspense>
    </Layout>
  );
}
