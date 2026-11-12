"use client";
import React, { createContext, useContext, useEffect, useState } from "react";
import { auth, provider, signInWithPopup, signOut } from "../firebase";
import { apiUrl } from "../apiConfig";
import LandingPage from "./LandingPage";
import { Loader } from "./icons";

// Closing or re-clicking the Google popup is the person's own choice, not an
// error worth reporting.
const DISMISSED_POPUP = new Set(["auth/popup-closed-by-user", "auth/cancelled-popup-request", "auth/user-cancelled"]);

const LOGIN_ERRORS = {
  "auth/popup-blocked": "Your browser blocked the sign-in window. Allow pop-ups for this site and try again.",
  "auth/network-request-failed": "Can't reach Google right now. Check your connection and try again.",
  "auth/unauthorized-domain": "Sign-in isn't enabled for this web address. Contact your administrator.",
};

const AuthContext = createContext({});

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loginError, setLoginError] = useState(null);
  const [signingIn, setSigningIn] = useState(false);

  useEffect(() => {
    return auth.onAuthStateChanged((u) => {
      setUser(u);
      setLoading(false);
    });
  }, []);

  const login = async () => {
    setLoginError(null);
    setSigningIn(true);
    try {
      await signInWithPopup(auth, provider);
    } catch (error) {
      if (!DISMISSED_POPUP.has(error?.code)) {
        setLoginError(LOGIN_ERRORS[error?.code] || "Sign-in didn't work. Please try again.");
      }
    } finally {
      setSigningIn(false);
    }
  };

  const logout = () => signOut(auth);

  if (loading) {
    return (
      <div role="status" aria-label="Loading" style={{ display: "flex", justifyContent: "center", alignItems: "center", height: "100vh" }}>
        <Loader size={24} className="spin-animation" style={{ color: "var(--accent-color)" }} />
      </div>
    );
  }

  if (!user) {
    return <LandingPage onLogin={login} signingIn={signingIn} error={loginError} />;
  }

  return (
    <AuthContext.Provider value={{ user, logout }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);

export const getAuthToken = async () => {
  const user = auth.currentUser;
  if (!user) throw new Error("Not logged in");
  return user.getIdToken();
};

// `url` is an API path ("/api/...") resolved against NEXT_PUBLIC_API_BASE_URL.
export const fetchWithAuth = async (url, options = {}) => {
  const token = await getAuthToken();
  const headers = {
    ...options.headers,
    "Authorization": `Bearer ${token}`
  };
  return fetch(apiUrl(url), { ...options, headers });
};
