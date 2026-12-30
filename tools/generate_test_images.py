import argparse
from datetime import datetime, timedelta
from pathlib import Path
import random
from PIL import ExifTags, Image, ImageDraw, ImageFont


def parse_size(size_str: str) -> tuple[int, int]:
  """Parst einen String wie '1280x720' in (width, height)."""
  try:
    width_str, height_str = size_str.lower().split("x")
    width, height = int(width_str), int(height_str)
    if width <= 0 or height <= 0:
      raise ValueError
    return width, height
  except ValueError:
    raise argparse.ArgumentTypeError(
        f"Ungültiges Format '{size_str}'. Erwartet wird BREITExHÖHE (z. B."
        " 1280x720)."
    )


def get_contrasting_text_color(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
  """Wählt automatisch Schwarz oder Weiß als Textfarbe für optimalen Kontrast."""
  r, g, b = rgb
  brightness = (r * 299 + g * 587 + b * 114) / 1000
  return (0, 0, 0) if brightness > 128 else (255, 255, 255)


def load_font(size: int):
  """Lädt eine skalierbare Schriftart oder nutzt den Pillow-Fallback."""
  font_candidates = [
      "arial.ttf",
      "DejaVuSans.ttf",
      "LiberationSans-Regular.ttf",
      "/System/Library/Fonts/Helvetica.ttc",
  ]
  for font_name in font_candidates:
    try:
      return ImageFont.truetype(font_name, size)
    except OSError:
      continue
  try:
    return ImageFont.load_default(size=size)
  except TypeError:
    return ImageFont.load_default()


def decimal_to_dms(deg: float) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
  """Wandelt Dezimalgrad in EXIF-konforme (Grad, Minute, Sekunde)-Rationale um."""
  d = int(abs(deg))
  m_float = (abs(deg) - d) * 60
  m = int(m_float)
  s = round((m_float - m) * 60 * 100)
  return ((d, 1), (m, 1), (s, 100))


def build_exif_bytes(
    dt: datetime,
    width: int,
    height: int,
    make: str,
    model: str,
    gps: tuple[float, float] | None = None,
) -> bytes:
  """Erstellt ein vollständiges EXIF-Datenpaket für Pillow."""
  exif = Image.Exif()

  # EXIF-Standardformat für Zeitstempel: "YYYY:MM:DD HH:MM:SS"
  exif_time = dt.strftime("%Y:%m:%d %H:%M:%S")

  # Haupt-IFD (0th)
  exif[ExifTags.Base.Make] = make
  exif[ExifTags.Base.Model] = model
  exif[ExifTags.Base.Software] = "Python TestImageGenerator"
  exif[ExifTags.Base.DateTime] = exif_time
  exif[ExifTags.Base.ImageWidth] = width
  exif[ExifTags.Base.ImageLength] = height

  # Exif-Sub-IFD (Aufnahmedaten)
  exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
  exif_ifd[ExifTags.Base.DateTimeOriginal] = exif_time
  exif_ifd[ExifTags.Base.DateTimeDigitized] = exif_time
  exif_ifd[0xA002] = width   # PixelXDimension
  exif_ifd[0xA003] = height  # PixelYDimension
  exif_ifd[ExifTags.Base.UserComment] = f"Generiertes Testbild vom {exif_time}"

  # Optional: GPS-IFD hinzufügen
  if gps is not None:
    lat, lon = gps
    gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps_ifd[ExifTags.GPS.GPSLatitudeRef] = "N" if lat >= 0 else "S"
    gps_ifd[ExifTags.GPS.GPSLatitude] = decimal_to_dms(lat)
    gps_ifd[ExifTags.GPS.GPSLongitudeRef] = "E" if lon >= 0 else "W"
    gps_ifd[ExifTags.GPS.GPSLongitude] = decimal_to_dms(lon)

  return exif.tobytes()


def generate_images(
    output_dir: Path,
    count: int,
    width: int,
    height: int,
    img_format: str,
    make: str,
    model: str,
    gps: tuple[float, float] | None,
):
  output_dir.mkdir(parents=True, exist_ok=True)
  base_time = datetime.now()

  font_size = max(16, int(height * 0.06))
  font = load_font(font_size)

  ext = "jpg" if img_format == "JPEG" else "png"

  for i in range(count):
    current_time = base_time + timedelta(seconds=i)
    display_text = current_time.strftime("%Y-%m-%d %H:%M:%S")
    file_name = f"{current_time.strftime('%Y-%m-%d_%H-%M-%S')}.{ext}"
    file_path = output_dir / file_name

    bg_color = (
        random.randint(0, 255),
        random.randint(0, 255),
        random.randint(0, 255),
    )
    text_color = get_contrasting_text_color(bg_color)

    img = Image.new("RGB", (width, height), color=bg_color)
    draw = ImageDraw.Draw(img)

    bbox = draw.textbbox((0, 0), display_text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = (width - text_width) / 2
    y = (height - text_height) / 2

    draw.text((x, y), display_text, fill=text_color, font=font)

    exif_bytes = build_exif_bytes(
        dt=current_time,
        width=width,
        height=height,
        make=make,
        model=model,
        gps=gps,
    )

    save_kwargs = {"exif": exif_bytes}
    if img_format == "JPEG":
      save_kwargs["quality"] = 90

    img.save(file_path, img_format, **save_kwargs)
    print(f"[{i + 1}/{count}] Gespeichert mit EXIF: {file_path}")


def main():
  script_dir = Path(__file__).resolve().parent

  parser = argparse.ArgumentParser(
      description="Generiert Testbilder mit Datum, Uhrzeit und EXIF-Metadaten.",
      formatter_class=argparse.ArgumentDefaultsHelpFormatter,
  )
  parser.add_argument(
      "-o",
      "--output",
      type=Path,
      default=script_dir,
      help="Zielverzeichnis für die generierten Bilder",
  )
  parser.add_argument(
      "-n",
      "--count",
      type=int,
      default=10,
      help="Anzahl der zu generierenden Bilder",
  )
  parser.add_argument(
      "-s",
      "--size",
      type=parse_size,
      default=(1280, 720),
      metavar="BREITExHÖHE",
      help="Abmaße der Bilder im Format BREITExHÖHE",
  )
  parser.add_argument(
      "-W",
      "--width",
      type=int,
      default=None,
      help="Überschreibt nur die Bildbreite in Pixeln",
  )
  parser.add_argument(
      "-H",
      "--height",
      type=int,
      default=None,
      help="Überschreibt nur die Bildhöhe in Pixeln",
  )
  parser.add_argument(
      "-f",
      "--format",
      choices=["jpg", "png"],
      default="jpg",
      help="Bildformat (jpg wird für maximale EXIF-Kompatibilität empfohlen)",
  )
  parser.add_argument(
      "--make",
      type=str,
      default="TestCam",
      help="EXIF-Kamerahersteller (Make)",
  )
  parser.add_argument(
      "--model",
      type=str,
      default="Virtual-1",
      help="EXIF-Kameramodell (Model)",
  )
  parser.add_argument(
      "--gps",
      type=float,
      nargs=2,
      metavar=("LAT", "LON"),
      default=None,
      help="Optionale GPS-Koordinaten, z. B. --gps 52.3195 13.6317",
  )

  args = parser.parse_args()

  if args.count < 1:
    parser.error("--count muss mindestens 1 sein.")

  width, height = args.size
  if args.width is not None:
    width = args.width
  if args.height is not None:
    height = args.height

  img_format = "JPEG" if args.format == "jpg" else "PNG"
  gps = tuple(args.gps) if args.gps else None

  generate_images(
      output_dir=args.output,
      count=args.count,
      width=width,
      height=height,
      img_format=img_format,
      make=args.make,
      model=args.model,
      gps=gps,
  )


if __name__ == "__main__":
  main()
