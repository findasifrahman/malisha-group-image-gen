"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { COMPANY_BLUEPRINTS } from "@/lib/mock-data";
import { discoverBrandProfile, getBrandAssets, getBrands, updateBrand, uploadBrandAsset } from "@/lib/api";
import type { Brand, BrandAsset } from "@/lib/types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

function contactValue(contactInfo: Record<string, unknown> | undefined, key: string): string {
  const value = contactInfo?.[key];
  if (Array.isArray(value)) {
    return value.join("\n");
  }
  return typeof value === "string" ? value : "";
}

function parseSocialLinks(value: string): string[] {
  return value
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean);
}

async function normalizeImageFile(file: File, options: { kind: "logo" | "qr" }): Promise<File> {
  const image = await createImageBitmap(file);
  const size = 1024;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return file;
  }
  ctx.clearRect(0, 0, size, size);
  ctx.fillStyle = options.kind === "qr" ? "#FFFFFF" : "transparent";
  ctx.fillRect(0, 0, size, size);

  const scale = Math.min(size / image.width, size / image.height);
  const drawWidth = Math.max(1, Math.round(image.width * scale));
  const drawHeight = Math.max(1, Math.round(image.height * scale));
  const offsetX = Math.round((size - drawWidth) / 2);
  const offsetY = Math.round((size - drawHeight) / 2);
  ctx.drawImage(image, offsetX, offsetY, drawWidth, drawHeight);

  const blob: Blob | null = await new Promise((resolve) => canvas.toBlob((value) => resolve(value), "image/png", 0.98));
  if (!blob) return file;
  return new File([blob], `${file.name.replace(/\.[^.]+$/, "") || options.kind}.png`, { type: "image/png" });
}

export function AdminPanel() {
  const queryClient = useQueryClient();
  const brandsQuery = useQuery({
    queryKey: ["admin-brands"],
    queryFn: getBrands
  });
  const [selectedBrandId, setSelectedBrandId] = useState<string>("");
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [qrFile, setQrFile] = useState<File | null>(null);
  const [logoPreview, setLogoPreview] = useState<string>("");
  const [qrPreview, setQrPreview] = useState<string>("");
  const [normalizingLogo, setNormalizingLogo] = useState(false);
  const [normalizingQr, setNormalizingQr] = useState(false);
  const logoInputRef = useRef<HTMLInputElement | null>(null);
  const qrInputRef = useRef<HTMLInputElement | null>(null);
  const [form, setForm] = useState({
    name: "",
    description: "",
    primary_color: "",
    secondary_color: "",
    logo_placeholder: "",
    voice_tone: "",
    default_language: "",
    address: "",
    phone: "",
    website: "",
    social_links: ""
  });

  const fallbackBrands = useMemo(
    () =>
      COMPANY_BLUEPRINTS.map((company) => ({
        id: company.slug,
        slug: company.slug,
        name: company.title,
        description: company.summary,
        primary_color: company.accent,
        secondary_color: company.accentSecondary,
        logo_placeholder: company.title,
        contact_info: { website: company.website },
        voice_tone: "",
        default_language: "en"
      })),
    []
  );

  const brandOptions = brandsQuery.data?.length ? brandsQuery.data : fallbackBrands;

  const selectedBrand = useMemo<Brand | null>(() => {
    if (!brandOptions.length) return null;
    return (brandOptions.find((brand) => brand.id === selectedBrandId) || brandOptions[0] || null) as Brand;
  }, [brandOptions, selectedBrandId]);

  useEffect(() => {
    if (!brandOptions.length) return;
    if (!selectedBrandId || !brandOptions.some((brand) => brand.id === selectedBrandId)) {
      setSelectedBrandId(brandOptions[0].id);
    }
  }, [brandOptions, selectedBrandId]);

  useEffect(() => {
    if (!selectedBrand) return;
    setForm({
      name: selectedBrand.name || "",
      description: selectedBrand.description || "",
      primary_color: selectedBrand.primary_color || "",
      secondary_color: selectedBrand.secondary_color || "",
      logo_placeholder: selectedBrand.logo_placeholder || "",
      voice_tone: selectedBrand.voice_tone || "",
      default_language: selectedBrand.default_language || "",
      address: contactValue(selectedBrand.contact_info as Record<string, unknown> | undefined, "address"),
      phone: contactValue(selectedBrand.contact_info as Record<string, unknown> | undefined, "phone"),
      website: contactValue(selectedBrand.contact_info as Record<string, unknown> | undefined, "website"),
      social_links: contactValue(selectedBrand.contact_info as Record<string, unknown> | undefined, "social_links")
    });
  }, [selectedBrand]);

  const assetsQuery = useQuery({
    queryKey: ["brand-assets", selectedBrand?.id],
    queryFn: () => (selectedBrand?.id ? getBrandAssets(selectedBrand.id) : Promise.resolve([])),
    enabled: Boolean(selectedBrand?.id)
  });

  const updateMutation = useMutation({
    mutationFn: async () => {
      if (!selectedBrand) throw new Error("Select a brand first");
      const contact_info = {
        ...(selectedBrand.contact_info || {}),
        address: form.address.trim(),
        phone: form.phone.trim(),
        website: form.website.trim(),
        social_links: parseSocialLinks(form.social_links)
      };
      return updateBrand(selectedBrand.id, {
        name: form.name.trim() || undefined,
        description: form.description.trim() || undefined,
        primary_color: form.primary_color.trim() || undefined,
        secondary_color: form.secondary_color.trim() || undefined,
        logo_placeholder: form.logo_placeholder.trim() || undefined,
        voice_tone: form.voice_tone.trim() || undefined,
        default_language: form.default_language.trim() || undefined,
        contact_info
      });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-brands"] });
      await queryClient.invalidateQueries({ queryKey: ["brands"] });
    }
  });

  const uploadMutation = useMutation({
    mutationFn: async () => {
      if (!selectedBrand) throw new Error("Select a brand first");
      const uploads: Promise<BrandAsset>[] = [];
      if (logoFile) {
        uploads.push(uploadBrandAsset({ brandId: selectedBrand.id, assetType: "logo", file: logoFile }));
      }
      if (qrFile) {
        uploads.push(uploadBrandAsset({ brandId: selectedBrand.id, assetType: "qr", file: qrFile }));
      }
      return Promise.all(uploads);
    },
    onSuccess: async () => {
      setLogoFile(null);
      setQrFile(null);
      setLogoPreview("");
      setQrPreview("");
      await queryClient.invalidateQueries({ queryKey: ["brand-assets", selectedBrand?.id] });
      await queryClient.invalidateQueries({ queryKey: ["admin-brands"] });
    }
  });

  const discoverMutation = useMutation({
    mutationFn: async () => {
      if (!selectedBrand) throw new Error("Select a brand first");
      return discoverBrandProfile({
        brandId: selectedBrand.id,
        websiteUrl: form.website.trim() || undefined,
        persist: true
      });
    },
    onSuccess: async (discovery) => {
      setForm((current) => ({
        ...current,
        primary_color: discovery.primary_color || current.primary_color,
        secondary_color: discovery.secondary_color || current.secondary_color,
        voice_tone: discovery.voice_tone || current.voice_tone,
        website: discovery.website_url || current.website,
        phone: discovery.phone || current.phone,
        address: discovery.address || current.address,
        social_links: (discovery.social_links || []).join("\n") || current.social_links
      }));
      await queryClient.invalidateQueries({ queryKey: ["admin-brands"] });
      await queryClient.invalidateQueries({ queryKey: ["brand-assets", selectedBrand?.id] });
    }
  });

  const currentAssets = assetsQuery.data || [];
  const persistableBrand = Boolean(selectedBrand?.id && /^[0-9a-fA-F-]{36}$/.test(selectedBrand.id));

  async function handleLogoSelected(file: File | null) {
    if (!file) {
      setLogoFile(null);
      setLogoPreview("");
      return;
    }
    setNormalizingLogo(true);
    try {
      const normalized = await normalizeImageFile(file, { kind: "logo" });
      setLogoFile(normalized);
      setLogoPreview((current) => {
        if (current) URL.revokeObjectURL(current);
        return URL.createObjectURL(normalized);
      });
    } finally {
      setNormalizingLogo(false);
    }
  }

  async function handleQrSelected(file: File | null) {
    if (!file) {
      setQrFile(null);
      setQrPreview("");
      return;
    }
    setNormalizingQr(true);
    try {
      const normalized = await normalizeImageFile(file, { kind: "qr" });
      setQrFile(normalized);
      setQrPreview((current) => {
        if (current) URL.revokeObjectURL(current);
        return URL.createObjectURL(normalized);
      });
    } finally {
      setNormalizingQr(false);
    }
  }

  const uploadDisabled = !selectedBrand || uploadMutation.isPending || (!logoFile && !qrFile);

  return (
    <div className="admin-shell">
      <header className="admin-header">
        <div>
          <div className="admin-kicker">Admin</div>
          <h1>Brand settings and asset vault</h1>
          <p>Upload logo and QR assets once per company, then the generator composes them into the final poster, PPT, and video output.</p>
        </div>
        <div className="admin-pill">No auth during local dev</div>
      </header>

      <div className="admin-content">
      <section className="admin-card">
        <div className="admin-grid">
          <label className="admin-field">
            <span>Company</span>
            <select
              value={selectedBrand?.id || ""}
              onChange={(event) => setSelectedBrandId(event.target.value)}
            >
              {brandOptions.map((brand) => (
                <option key={brand.id} value={brand.id}>
                  {brand.name}
                </option>
              ))}
            </select>
          </label>
          <label className="admin-field">
            <span>Brand name</span>
            <input value={form.name} onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))} placeholder={selectedBrand?.name || ""} />
          </label>
          <label className="admin-field">
            <span>Primary color</span>
            <input value={form.primary_color} onChange={(event) => setForm((current) => ({ ...current, primary_color: event.target.value }))} placeholder="#2F80ED" />
          </label>
          <label className="admin-field">
            <span>Secondary color</span>
            <input value={form.secondary_color} onChange={(event) => setForm((current) => ({ ...current, secondary_color: event.target.value }))} placeholder="#56CCF2" />
          </label>
          <label className="admin-field">
            <span>Logo placeholder</span>
            <input value={form.logo_placeholder} onChange={(event) => setForm((current) => ({ ...current, logo_placeholder: event.target.value }))} placeholder="Brand logo label" />
          </label>
          <label className="admin-field">
            <span>Voice tone</span>
            <input value={form.voice_tone} onChange={(event) => setForm((current) => ({ ...current, voice_tone: event.target.value }))} placeholder="clear, supportive, instructive" />
          </label>
          <label className="admin-field">
            <span>Language</span>
            <input value={form.default_language} onChange={(event) => setForm((current) => ({ ...current, default_language: event.target.value }))} placeholder="en" />
          </label>
          <label className="admin-field">
            <span>Website</span>
            <input value={form.website} onChange={(event) => setForm((current) => ({ ...current, website: event.target.value }))} placeholder="https://..." />
          </label>
          <div className="admin-field admin-span-2">
            <span>Website discovery</span>
            <div className="admin-inline-row">
              <div className="admin-help">
                Pull colors, phone, address, and social links from the website. Logo and QR stay manual.
              </div>
              <button
                type="button"
                className="ghost-button"
                onClick={() => void discoverMutation.mutateAsync()}
                disabled={!selectedBrand || discoverMutation.isPending || !persistableBrand}
              >
                {discoverMutation.isPending ? "Researching..." : "Research website"}
              </button>
            </div>
          </div>
          <label className="admin-field">
            <span>Phone</span>
            <input value={form.phone} onChange={(event) => setForm((current) => ({ ...current, phone: event.target.value }))} placeholder="+880..." />
          </label>
          <label className="admin-field admin-span-2">
            <span>Address</span>
            <textarea value={form.address} onChange={(event) => setForm((current) => ({ ...current, address: event.target.value }))} placeholder="Full address" />
          </label>
          <label className="admin-field admin-span-2">
            <span>Social links</span>
            <textarea value={form.social_links} onChange={(event) => setForm((current) => ({ ...current, social_links: event.target.value }))} placeholder="One link per line" />
          </label>
          <label className="admin-field">
            <span>Logo upload</span>
            <input
              ref={logoInputRef}
              type="file"
              accept="image/*"
              onChange={(event) => void handleLogoSelected(event.target.files?.[0] || null)}
            />
            <div className="admin-upload-preview">
              {logoPreview ? <img src={logoPreview} alt="Logo preview" /> : <div className="admin-upload-placeholder">Logo preview</div>}
              <div className="admin-upload-meta">
                <div>{logoFile?.name || "Choose a logo image"}</div>
                <button type="button" className="ghost-button" onClick={() => logoInputRef.current?.click()}>
                  Choose logo
                </button>
              </div>
            </div>
            <div className="admin-help">{normalizingLogo ? "Normalizing logo..." : "Logo is centered into a square preview before upload."}</div>
          </label>
          <label className="admin-field">
            <span>QR upload</span>
            <input
              ref={qrInputRef}
              type="file"
              accept="image/*"
              onChange={(event) => void handleQrSelected(event.target.files?.[0] || null)}
            />
            <div className="admin-upload-preview">
              {qrPreview ? <img src={qrPreview} alt="QR preview" /> : <div className="admin-upload-placeholder">QR preview</div>}
              <div className="admin-upload-meta">
                <div>{qrFile?.name || "Choose a QR image"}</div>
                <button type="button" className="ghost-button" onClick={() => qrInputRef.current?.click()}>
                  Choose QR
                </button>
              </div>
            </div>
            <div className="admin-help">{normalizingQr ? "Normalizing QR..." : "QR is normalized into a square white background before upload."}</div>
          </label>
        </div>

        <div className="admin-actions">
          <button type="button" className="primary-rail-button" onClick={() => void updateMutation.mutateAsync()} disabled={!selectedBrand || updateMutation.isPending}>
            {updateMutation.isPending ? "Saving..." : "Save brand details"}
          </button>
          <button type="button" className="ghost-button" onClick={() => void uploadMutation.mutateAsync()} disabled={uploadDisabled}>
            {uploadMutation.isPending ? "Uploading..." : "Upload assets"}
          </button>
          <div className="admin-mini-note">Logo and QR are uploaded manually, then injected into final outputs.</div>
        </div>
      </section>

      <section className="admin-card">
        <div className="admin-section-title">Stored project data</div>
        <div className="admin-summary">
          <div><strong>Address:</strong> {contactValue(selectedBrand?.contact_info as Record<string, unknown> | undefined, "address") || "Not set"}</div>
          <div><strong>Phone:</strong> {contactValue(selectedBrand?.contact_info as Record<string, unknown> | undefined, "phone") || "Not set"}</div>
          <div><strong>Website:</strong> {contactValue(selectedBrand?.contact_info as Record<string, unknown> | undefined, "website") || "Not set"}</div>
          <div><strong>Social links:</strong> {contactValue(selectedBrand?.contact_info as Record<string, unknown> | undefined, "social_links") || "Not set"}</div>
        </div>
      </section>

      <section className="admin-card">
        <div className="admin-section-title">Brand assets</div>
        <div className="asset-grid">
          {currentAssets.map((asset) => (
            <div className="asset-card" key={asset.id}>
              <div className="asset-preview">
                <img
                  src={asset.public_url || `${API_BASE_URL}/v1/admin/brand-assets/${asset.id}/file`}
                  alt={asset.file_name}
                />
              </div>
              <div className="asset-meta">
                <div className="asset-title">{asset.asset_type}</div>
                <div className="asset-subtitle">{asset.file_name}</div>
              </div>
            </div>
          ))}
          {!currentAssets.length ? <div className="admin-empty">No assets uploaded yet.</div> : null}
        </div>
      </section>
      </div>
    </div>
  );
}
