// One employee's HR record as the Add popup and the employee's page
// edit it (components/EmployeeFields.tsx).

export interface EmployeeDraft {
  name: string;
  is_active: boolean;
  hourly_rate: number;
  hired_on: string;
  date_of_birth: string;
  email: string;
  phone: string;
  address_line1: string;
  address_line2: string;
  payroll_schedule: string;
}

export const BLANK_EMPLOYEE: EmployeeDraft = {
  name: "", is_active: true, hourly_rate: 0,
  hired_on: "", date_of_birth: "", email: "", phone: "",
  address_line1: "", address_line2: "", payroll_schedule: "",
};
