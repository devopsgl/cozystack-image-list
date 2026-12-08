# Cozystack Image List

[English](#english) · [Türkçe](#türkçe)

## English

Generate a sorted, deduplicated list of container image references for a Cozystack release. The Python scanner downloads the published `cozystack-packages` OCI artifact from GitHub Container Registry (GHCR), scans package files and bundled Helm subcharts, and collects additional references from Helm-rendered manifests.

### Run with Python

Use Python 3.12 or newer, PyYAML, and Helm on your `PATH`.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install PyYAML
python cozy-package-images.py v1.7.3 -o images-all.txt
```

Replace `v1.7.3` with the release you want to scan. The output file contains one image reference per line.

| Option | Purpose |
| --- | --- |
| `-o FILE` | Save to a custom path. With Python, the default is `cozystack-<version>-images.txt`. Use `-o -` for standard output. |
| `--static-only` | Scan package files without requiring Helm. |
| `--archive FILE` | Read the downloaded OCI content layer (`.tar.gz`) for the selected release and skip the GHCR download. |

### Scope

The scanner renders charts with their default Helm values and reports failed renders. Charts that depend on cluster settings and images selected by custom values or by operators at runtime can require additional inventory before an air-gap migration.

## Türkçe

Bir Cozystack sürümündeki konteyner imajı referanslarını sıralayıp tekilleştirir. Python betiği GHCR’de yayımlanan `cozystack-packages` OCI paketini indirir, paket dosyalarını ve içindeki Helm alt chart’larını tarar, Helm’in ürettiği manifestlerdeki referansları da listeye ekler.

### Python ile çalıştırma

Python 3.12 veya üzeri, PyYAML ve `PATH` üzerinde Helm gerekir.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install PyYAML
python cozy-package-images.py v1.7.3 -o images-all.txt
```

Taramak istediğin sürüme göre `v1.7.3` değerini değiştir. Çıktı dosyasında her satırda bir imaj referansı bulunur.

| Seçenek | İşlevi |
| --- | --- |
| `-o DOSYA` | Çıktı yolunu belirler. Python ile varsayılan dosya `cozystack-<sürüm>-images.txt`. Standart çıktı için `-o -` kullan. |
| `--static-only` | Paket dosyalarını Helm gerektirmeden tarar. |
| `--archive DOSYA` | Seçilen sürümün önceden indirilmiş OCI içerik katmanını (`.tar.gz`) okur ve GHCR indirmesini atlar. |

### Kapsam

Betik chart’ları varsayılan Helm değerleriyle işler ve hata verenleri bildirir. Cluster ayarlarına bağlı chart’lar ve özel değerlerle veya operatörler tarafından çalışma anında seçilen imajlar için air-gap geçişinden önce ek bir tarama gerekebilir.
