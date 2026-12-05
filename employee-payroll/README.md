# Employee Payroll and Payslip Generator

A simple local Flask application for employee management, monthly payroll processing, and PDF payslips.

## Requirements
- Python 3.10 or newer
- Internet connection for the Bootstrap 5 stylesheet (the application and database run locally)

## Install and run (Windows)
1. Extract `employee-payroll.zip`.
2. Open the extracted `employee-payroll` folder in VS Code.
3. Open the VS Code terminal in that folder.
4. Create a virtual environment:
   ```powershell
   py -m venv venv
   ```
5. Activate it:
   ```powershell
   .\venv\Scripts\activate
   ```
6. Install packages:
   ```powershell
   python -m pip install -r requirements.txt
   ```
7. Start the website:
   ```powershell
   python app.py
   ```
8. Open http://127.0.0.1:5000 in your browser.

## Install and run (Linux / macOS)
```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

The SQLite database (`payroll.db`) is created automatically the first time the app starts. It remains in the project folder, so your records persist after closing and restarting the application.

## Important notes
- Employee IDs are generated automatically (EMP0001, EMP0002, ...).
- Employees with payroll history cannot be deleted, protecting historical records.
- Payroll is unique per employee, month, and year.
- Salary and employee details are snapshotted when payroll is saved, so editing an employee later does not alter an old payslip.
- The payslip PDF currently uses the sample company name/address in `app.py` and `templates/payslip_detail.html`. Change those values to your organisation's details before use.
- The "Active Employees" count means all employee records currently stored; this simple version does not include an active/inactive status field.
- For production use, add authentication, CSRF protection, backups, and configure a private secret key. This starter app is intended for local use.
