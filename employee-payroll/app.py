from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
import calendar
import os

from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file, abort
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from database import db, init_db
from models import Employee, Payroll

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-local-secret-key")
init_db(app)

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
COMPANY_NAME = "Your Company Name"
COMPANY_ADDRESS = "Company Address, City, State, PIN"

def money(value):
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)

def parse_money(value, label):
    try:
        number = Decimal((value or "0").strip())
        if not number.is_finite() or number < 0:
            raise ValueError
        return money(number)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label} must be a valid non-negative amount.")

def employee_form_data(form):
    required = ["name", "email", "phone", "department", "designation", "joining_date", "basic_salary"]
    for field in required:
        if not form.get(field, "").strip():
            raise ValueError(f"{field.replace('_', ' ').title()} is required.")
    try:
        joining_date = datetime.strptime(form["joining_date"], "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Enter a valid joining date.")
    data = {
        "name": form["name"].strip(), "email": form["email"].strip(),
        "phone": form["phone"].strip(), "department": form["department"].strip(),
        "designation": form["designation"].strip(), "joining_date": joining_date,
    }
    for field in ["basic_salary", "hra", "da", "other_allowances", "pf", "professional_tax", "other_deductions"]:
        data[field] = parse_money(form.get(field, "0"), field.replace("_", " ").title())
    if data["basic_salary"] <= 0:
        raise ValueError("Basic salary must be greater than zero.")
    return data

@app.template_filter("inr")
def inr(value):
    return f"₹{money(value):,.2f}"

@app.template_filter("month_name")
def month_name(value):
    return calendar.month_name[int(value)]

@app.route("/")
def dashboard():
    employees = Employee.query.order_by(Employee.id.desc()).all()
    active_count = len(employees)  # This simple version treats every stored employee as active.
    current = datetime.now()
    month_payrolls = Payroll.query.filter_by(month=current.month, year=current.year).all()
    total_monthly = sum((money(p.net_salary) for p in month_payrolls), ZERO)
    total_processed = db.session.query(db.func.count(Payroll.id)).scalar() or 0
    recent_payrolls = Payroll.query.order_by(Payroll.created_at.desc()).limit(5).all()
    recent_employees = Employee.query.order_by(Employee.id.desc()).limit(5).all()
    monthly = db.session.query(Payroll.year, Payroll.month, db.func.sum(Payroll.net_salary)).group_by(
        Payroll.year, Payroll.month).order_by(Payroll.year.desc(), Payroll.month.desc()).limit(6).all()
    monthly_summary = [{"year": y, "month": m, "total": total} for y, m, total in monthly]
    return render_template("dashboard.html", total_employees=len(employees), active_employees=active_count,
                           total_monthly=total_monthly, total_processed=total_processed,
                           recent_payrolls=recent_payrolls, recent_employees=recent_employees,
                           monthly_summary=monthly_summary)

@app.route("/employees")
def employees():
    q = request.args.get("q", "").strip()
    query = Employee.query
    if q:
        query = query.filter(or_(Employee.name.ilike(f"%{q}%"), Employee.employee_code.ilike(f"%{q}%")))
    return render_template("employees.html", employees=query.order_by(Employee.id.desc()).all(), q=q)

@app.route("/employees/add", methods=["GET", "POST"])
def add_employee():
    if request.method == "POST":
        try:
            data = employee_form_data(request.form)
            last_id = (db.session.query(db.func.max(Employee.id)).scalar() or 0) + 1
            employee = Employee(employee_code=f"EMP{last_id:04d}", **data)
            db.session.add(employee)
            db.session.commit()
            flash(f"Employee {employee.employee_code} added successfully.", "success")
            return redirect(url_for("employees"))
        except ValueError as exc:
            flash(str(exc), "danger")
        except IntegrityError:
            db.session.rollback()
            flash("Email address is already registered.", "danger")
        except SQLAlchemyError:
            db.session.rollback()
            flash("Could not save employee. Please try again.", "danger")
    return render_template("add_employee.html")

@app.route("/employees/<int:employee_id>/edit", methods=["GET", "POST"])
def edit_employee(employee_id):
    employee = Employee.query.get_or_404(employee_id)
    if request.method == "POST":
        try:
            data = employee_form_data(request.form)
            for key, value in data.items():
                setattr(employee, key, value)
            db.session.commit()
            flash("Employee updated successfully.", "success")
            return redirect(url_for("employees"))
        except ValueError as exc:
            flash(str(exc), "danger")
        except IntegrityError:
            db.session.rollback()
            flash("That email address is already used by another employee.", "danger")
        except SQLAlchemyError:
            db.session.rollback()
            flash("Could not update employee. Please try again.", "danger")
    return render_template("edit_employee.html", employee=employee)

@app.route("/employees/<int:employee_id>/delete", methods=["POST"])
def delete_employee(employee_id):
    employee = Employee.query.get_or_404(employee_id)
    if employee.payrolls:
        flash("This employee has payroll history and cannot be deleted. You can retain the records instead.", "warning")
    else:
        db.session.delete(employee)
        db.session.commit()
        flash("Employee deleted.", "success")
    return redirect(url_for("employees"))

def calculate_payroll(employee, working_days, paid_days, lop_days):
    gross = money(employee.basic_salary) + money(employee.hra) + money(employee.da) + money(employee.other_allowances)
    lop = money((gross / Decimal(working_days)) * Decimal(lop_days))
    pf, pt, other = money(employee.pf), money(employee.professional_tax), money(employee.other_deductions)
    deductions = money(pf + pt + other + lop)
    net = money(gross - deductions)
    return {
        "basic_salary": money(employee.basic_salary), "hra": money(employee.hra), "da": money(employee.da),
        "other_allowances": money(employee.other_allowances), "gross_salary": money(gross),
        "pf": pf, "professional_tax": pt, "other_deductions": other,
        "lop_deduction": lop, "total_deductions": deductions, "net_salary": net
    }

@app.route("/payroll", methods=["GET", "POST"])
def payroll():
    if request.method == "POST":
        try:
            employee = Employee.query.get(int(request.form["employee_id"]))
            if not employee:
                raise ValueError("Please select a valid employee.")
            month, year = int(request.form["month"]), int(request.form["year"])
            working, paid, lop = int(request.form["working_days"]), int(request.form["paid_days"]), int(request.form["lop_days"])
            if month not in range(1, 13) or year < 2000 or year > 2100:
                raise ValueError("Select a valid payroll month and year.")
            if working < 1 or working > 31 or paid < 0 or lop < 0 or paid > working or lop > working or paid + lop != working:
                raise ValueError("Days must be valid. Paid days + loss of pay days must equal working days.")
            if Payroll.query.filter_by(employee_id=employee.id, month=month, year=year).first():
                raise ValueError("Payroll already exists for this employee and month/year.")
            calculation = calculate_payroll(employee, working, paid, lop)
            session["payroll_preview"] = {
                "employee_id": employee.id, "month": month, "year": year, "working_days": working,
                "paid_days": paid, "lop_days": lop,
                "employee_code": employee.employee_code, "employee_name": employee.name,
                "department": employee.department, "designation": employee.designation,
                "joining_date": employee.joining_date.isoformat(),
                **{k: str(v) for k, v in calculation.items()}
            }
            return redirect(url_for("payroll_preview"))
        except (ValueError, KeyError, TypeError) as exc:
            flash(str(exc) or "Please check the payroll details.", "danger")
    return render_template("payroll.html", employees=Employee.query.order_by(Employee.name).all(),
                           current_month=datetime.now().month, current_year=datetime.now().year)

@app.route("/payroll/preview")
def payroll_preview():
    data = session.get("payroll_preview")
    if not data:
        flash("Create a payroll calculation first.", "warning")
        return redirect(url_for("payroll"))
    return render_template("payroll_preview.html", p=data)

@app.route("/payroll/save", methods=["POST"])
def save_payroll():
    data = session.get("payroll_preview")
    if not data:
        flash("Payroll preview expired. Please calculate again.", "warning")
        return redirect(url_for("payroll"))
    try:
        if Payroll.query.filter_by(employee_id=data["employee_id"], month=data["month"], year=data["year"]).first():
            raise ValueError("Payroll already exists for this employee and month/year.")
        record = Payroll(
            employee_id=data["employee_id"], month=data["month"], year=data["year"],
            working_days=data["working_days"], paid_days=data["paid_days"], lop_days=data["lop_days"],
            employee_code=data["employee_code"], employee_name=data["employee_name"],
            department=data["department"], designation=data["designation"],
            joining_date=datetime.strptime(data["joining_date"], "%Y-%m-%d").date(),
            **{k: money(data[k]) for k in ["basic_salary", "hra", "da", "other_allowances", "gross_salary",
                "pf", "professional_tax", "other_deductions", "lop_deduction", "total_deductions", "net_salary"]}
        )
        db.session.add(record)
        db.session.commit()
        session.pop("payroll_preview", None)
        flash("Payroll saved successfully. You can download the payslip below.", "success")
        return redirect(url_for("payslips"))
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("payroll"))
    except SQLAlchemyError:
        db.session.rollback()
        flash("Could not save payroll. Please try again.", "danger")
        return redirect(url_for("payroll"))

@app.route("/payslips")
def payslips():
    q = request.args.get("q", "").strip()
    month = request.args.get("month", "").strip()
    year = request.args.get("year", "").strip()
    query = Payroll.query
    if q:
        query = query.filter(or_(Payroll.employee_name.ilike(f"%{q}%"), Payroll.employee_code.ilike(f"%{q}%")))
    if month.isdigit() and 1 <= int(month) <= 12:
        query = query.filter_by(month=int(month))
    if year.isdigit():
        query = query.filter_by(year=int(year))
    records = query.order_by(Payroll.year.desc(), Payroll.month.desc(), Payroll.created_at.desc()).all()
    years = [row[0] for row in db.session.query(Payroll.year).distinct().order_by(Payroll.year.desc()).all()]
    return render_template("payslips.html", records=records, q=q, month=month, year=year, years=years)

@app.route("/payslips/<int:payroll_id>")
def view_payslip(payroll_id):
    record = Payroll.query.get_or_404(payroll_id)
    return render_template("payslip_detail.html", p=record)

def build_pdf(p):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=42, leftMargin=42, topMargin=38, bottomMargin=38)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Company", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#17365d"), fontSize=18))
    styles.add(ParagraphStyle(name="Sub", parent=styles["Normal"], alignment=TA_CENTER, textColor=colors.HexColor("#555555")))
    styles.add(ParagraphStyle(name="Right", parent=styles["Normal"], alignment=TA_RIGHT))
    story = [Paragraph(COMPANY_NAME, styles["Company"]), Paragraph(COMPANY_ADDRESS, styles["Sub"]),
             Spacer(1, 10), Paragraph("EMPLOYEE PAYSLIP", styles["Heading1"]), Spacer(1, 8)]
    employee_rows = [
        ["Employee Name", p.employee_name, "Employee ID", p.employee_code],
        ["Department", p.department, "Designation", p.designation],
        ["Date of Joining", p.joining_date.strftime("%d-%m-%Y"), "Payroll Period", f"{calendar.month_name[p.month]} {p.year}"],
        ["Working Days", str(p.working_days), "Paid Days", str(p.paid_days)],
        ["Loss of Pay Days", str(p.lop_days), "Payroll ID", str(p.id)],
    ]
    t = Table(employee_rows, colWidths=[95, 155, 95, 155])
    t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#f2f5f9")),("GRID",(0,0),(-1,-1),.4,colors.HexColor("#d5dce5")),
                           ("FONTNAME",(0,0),(0,-1),"Helvetica-Bold"),("FONTNAME",(2,0),(2,-1),"Helvetica-Bold"),
                           ("FONTSIZE",(0,0),(-1,-1),8),("PADDING",(0,0),(-1,-1),7)]))
    story += [t, Spacer(1, 14)]
    rows = [["EARNINGS", "AMOUNT", "DEDUCTIONS", "AMOUNT"],
            ["Basic Salary", f"₹{p.basic_salary:,.2f}", "PF", f"₹{p.pf:,.2f}"],
            ["HRA", f"₹{p.hra:,.2f}", "Professional Tax", f"₹{p.professional_tax:,.2f}"],
            ["DA", f"₹{p.da:,.2f}", "Other Deductions", f"₹{p.other_deductions:,.2f}"],
            ["Other Allowances", f"₹{p.other_allowances:,.2f}", "Loss of Pay", f"₹{p.lop_deduction:,.2f}"],
            ["Gross Salary", f"₹{p.gross_salary:,.2f}", "Total Deductions", f"₹{p.total_deductions:,.2f}"]]
    t2 = Table(rows, colWidths=[145, 95, 145, 115])
    t2.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#17365d")),("TEXTCOLOR",(0,0),(-1,0),colors.white),
                            ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),.4,colors.HexColor("#d5dce5")),
                            ("FONTSIZE",(0,0),(-1,-1),8),("PADDING",(0,0),(-1,-1),8),
                            ("BACKGROUND",(0,-1),(-1,-1),colors.HexColor("#edf2f8")),("FONTNAME",(0,-1),(-1,-1),"Helvetica-Bold")]))
    story += [t2, Spacer(1, 18)]
    net = Table([[f"NET SALARY PAYABLE:  ₹{p.net_salary:,.2f}"]], colWidths=[500])
    net.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#e7f1ea")),("TEXTCOLOR",(0,0),(-1,-1),colors.HexColor("#155724")),
                             ("FONTNAME",(0,0),(-1,-1),"Helvetica-Bold"),("FONTSIZE",(0,0),(-1,-1),13),("ALIGN",(0,0),(-1,-1),"RIGHT"),("PADDING",(0,0),(-1,-1),12)]))
    story += [net, Spacer(1, 28), Paragraph("This is a computer-generated payslip.", styles["Sub"])]
    doc.build(story)
    buffer.seek(0)
    return buffer

@app.route("/payslips/<int:payroll_id>/download")
def download_payslip(payroll_id):
    record = Payroll.query.get_or_404(payroll_id)
    pdf = build_pdf(record)
    filename = f"Payslip_{record.employee_code}_{record.year}_{record.month:02d}.pdf"
    return send_file(pdf, as_attachment=True, download_name=filename, mimetype="application/pdf")

@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
