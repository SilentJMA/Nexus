"use client";

import { useState, useEffect } from "react";
import { fetchProjects, type Project } from "@/lib/api";

interface ProjectSelectorProps {
  value: string;
  onChange: (projectId: string) => void;
}

export default function ProjectSelector({
  value,
  onChange,
}: ProjectSelectorProps) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    fetchProjects()
      .then((data) => {
        setProjects(data);
        if (!value && data.length > 0) {
          onChange(data[0].id);
        }
      })
      .catch(() => setError(true))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) {
    return (
      <div className="h-9 w-40 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
    );
  }

  if (error || projects.length === 0) {
    return (
      <select
        disabled
        className="h-9 rounded border border-gray-300 bg-white px-3 text-sm text-gray-500 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-400"
      >
        <option>{error ? "Failed to load" : "No projects"}</option>
      </select>
    );
  }

  return (
    <select
      value={value}
      onChange={(e) => {
        onChange(e.target.value);
        try {
          localStorage.setItem("cerebras-kb-project", e.target.value);
        } catch {
          // localStorage unavailable
        }
      }}
      className="h-9 rounded border border-gray-300 bg-white px-3 text-sm text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100 dark:focus:border-blue-400 dark:focus:ring-blue-400"
    >
      {projects.map((project) => (
        <option key={project.id} value={project.id}>
          {project.name}
        </option>
      ))}
    </select>
  );
}
