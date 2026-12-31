"""Create the standalone repository-link PDF for submission."""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def create_pdf(output):
    """Write a one-page PDF with a visible, clickable GitHub URL."""
    output.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output), pagesize=A4)
    pdf.setTitle("Group 3 - Project GitHub Repository")
    pdf.setAuthor("Group 3")
    width, height = A4
    left = 56
    pdf.setFillColor(colors.HexColor("#17334d"))
    pdf.rect(0, height - 14, width, 14, fill=1, stroke=0)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(left, height - 76, "IoT COURSE PROJECT | GROUP 3")
    pdf.setFont("Helvetica-Bold", 24)
    pdf.drawString(left, height - 123, "Project Repository")
    pdf.setFillColor(colors.HexColor("#334155"))
    pdf.setFont("Helvetica", 14)
    pdf.drawString(left, height - 166, "Defending Against Traffic Inference Attacks")
    pdf.drawString(left, height - 187, "in Encrypted IoT Communication")
    pdf.setStrokeColor(colors.HexColor("#dbe3eb"))
    pdf.line(left, height - 214, width - left, height - 214)
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(left, height - 252, "GitHub repository")
    url = "https://github.com/ShaneKavinda/iot-group3"
    pdf.setFillColor(colors.HexColor("#1456b8"))
    pdf.setFont("Helvetica", 12)
    baseline = height - 280
    pdf.drawString(left, baseline, url)
    link_width = pdf.stringWidth(url, "Helvetica", 12)
    pdf.line(left, baseline - 2, left + link_width, baseline - 2)
    pdf.linkURL(url, (left, baseline - 4, left + link_width, baseline + 13),
                relative=0, thickness=0)
    pdf.setFillColor(colors.HexColor("#64748b"))
    pdf.setFont("Helvetica", 10)
    pdf.drawString(left, height - 308, "Click the link above to open the project's online repository.")
    pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    create_pdf(Path(__file__).resolve().parents[1] / "output" / "pdf"
               / "github_repository_group_3.pdf")
