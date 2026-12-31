import React, { createContext, useContext, useState, useEffect } from 'react';
import axios from 'axios';
import { jwtDecode } from 'jwt-decode';

interface User {
    id: number;
    username: string;
    role: string;
    // Add other fields from token if needed
}

interface AuthContextType {
  token: string | null;
  user: User | null;
  login: (token: string) => void;
  logout: () => void;
  refreshUser: () => Promise<void>;
  isAuthenticated: boolean;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(localStorage.getItem('token'));
  const [user, setUser] = useState<User | null>(null);

  // The token keeps the username and role of the login, so the current ones come from the API
  const refreshUser = async () => {
    try {
      const res = await axios.get('/users/me', {
        headers: { Authorization: `Bearer ${token}` }
      });
      const { id, username, role } = res.data;
      setUser(current => {
        // A late answer, for someone who has signed out in the meantime
        if (current?.id !== id) return current;
        // Nothing new: a new object would run every effect that depends on the user again
        if (current?.username === username && current?.role === role) return current;
        return { id, username, role };
      });
    } catch (err) {
      // After any other error the user stays as it is
      if (axios.isAxiosError(err) && err.response?.status === 401) logout();
    }
  };

  useEffect(() => {
    if (token) {
      localStorage.setItem('token', token);
      try {
          const decoded: any = jwtDecode(token);
          
          // Check for token expiration
          const currentTime = Date.now() / 1000;
          if (decoded.exp && decoded.exp < currentTime) {
              console.warn("Token expired");
              logout(); // Auto logout if expired
              return;
          }

          setUser({
              id: decoded.id,
              username: decoded.sub,
              role: decoded.role
          });
          refreshUser();
      } catch (e) {
          console.error("Invalid token", e);
          setUser(null);
          localStorage.removeItem('token'); // Clear invalid token
      }
    } else {
      localStorage.removeItem('token');
      setUser(null);
    }
  }, [token]);

  const login = (newToken: string) => {
    setToken(newToken);
  };

  const logout = () => {
    setToken(null);
  };

  return (
    <AuthContext.Provider value={{ token, user, login, logout, refreshUser, isAuthenticated: !!token }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
