"use client";

import { useState, useEffect } from "react";
import { fetchProjects, type Project } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface ProjectSelectorProps {
  value?: string;
  onChange?: (projectId: string) => void;
}

export default function ProjectSelector({
  value,
  onChange,
}: ProjectSelectorProps) {
  const { t } = useI18n();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [selectedId, setSelectedId] = useState(value || "");

  useEffect(() => {
    fetchProjects()
      .then((data) => {
        setProjects(data);
        if (!selectedId && data.length > 0) {
          setSelectedId(data[0].id);
          onChange?.(data[0].id);
        }
      })
      .catch(() => setError(true))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleChange = (newId: string) => {
    setSelectedId(newId);
    onChange?.(newId);
    try {
      localStorage.setItem("nexus-project", newId);
    } catch {
      // localStorage unavailable
    }
  };

  if (loading) {
    return (
      <div className="h-9 w-36 animate-pulse rounded-lg bg-secondary" />
    );
  }

  if (error || projects.length === 0) {
    return (
      <select
        disabled
        className="h-9 rounded-lg border border-border bg-card px-3 text-2sm text-muted-foreground"
      >
        <option>{error ? t("projsel.failed") : t("projsel.none")}</option>
      </select>
    );
  }

  return (
    <select
      value={value ?? selectedId}
      onChange={(e) => handleChange(e.target.value)}
      className="h-9 rounded-lg border border-border bg-card px-3 text-2sm text-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
    >
      {projects.map((project) => (
        <option key={project.id} value={project.id}>
          {project.name}
        </option>
      ))}
    </select>
  );
}
