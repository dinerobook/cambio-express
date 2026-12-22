// Spanish for the sidebar's group titles and page labels
// (UI-STANDARDS §10).
//
// NAV in components/navConfig.tsx stays in English: it is also the
// source of URLs (/hub/<slug>), page titles and breadcrumbs, and the
// "one name per page" guard compares those in English. The sidebar
// shows each label through `navWord()`. navWords.test.ts fails when a
// NAV title or label has no Spanish here, or when an entry here no
// longer matches anything in NAV.

import { getLanguage } from "./index";

export const NAV_WORDS_ES: Record<string, string> = {
  // Group titles
  "Dashboard": "Panel",
  "MSB": "MSB",
  "Retail": "Tienda",
  "Cash a check": "Cambiar un cheque",
  "Check cashing": "Cambio de cheques",
  "Reports": "Reportes",
  "Money": "Dinero",
  "Setup": "Preparación",
  "Stores": "Tiendas",
  "Account": "Cuenta",
  "System": "Sistema",
  "Developer": "Desarrollador",
  // Page labels
  "ACH batches": "Lotes ACH",
  "Bad checks": "Cheques rebotados",
  "Check cashing report": "Reporte de cambio de cheques",
  "Checks": "Cheques",
  "Compliance": "Cumplimiento",
  "Announcements": "Anuncios",
  "Data export": "Exportar datos",
  "Audit log": "Registro de auditoría",
  "Bank accounts": "Cuentas bancarias",
  "Bank & rules": "Banco y reglas",
  "Banks": "Bancos",
  "Reconcile": "Conciliar",
  "Billing": "Facturación",
  "Companies": "Empresas",
  "Customers": "Clientes",
  "Departments": "Departamentos",
  "Devices": "Dispositivos",
  "Employees": "Empleados",
  "Invites": "Invitaciones",
  "Lottery": "Lotería",
  "MSB daily book": "Libro diario MSB",
  "MSB reports": "Reportes MSB",
  "Maintenance": "Mantenimiento",
  "Department types": "Tipos de departamento",
  "Starting categories": "Categorías iniciales",
  "Starting lines": "Líneas iniciales",
  "My activity": "Mi actividad",
  "Notifications": "Notificaciones",
  "Monthly P&L": "P&L mensual",
  "Payroll": "Nómina",
  "People": "Personas",
  "Price book": "Lista de precios",
  "Punch credentials": "Credenciales de marcación",
  "Purchases": "Compras",
  "Retail P&L": "P&L de la tienda",
  "Returned checks": "Cheques devueltos",
  "Roles & access": "Roles y acceso",

  "Schedule": "Horario",
  "Settings": "Configuración",
  "Store settings": "Configuración de la tienda",
  "Daily book": "Libro diario",
  "Chart of accounts": "Catálogo de cuentas",
  "Categories": "Categorías",
  "Fuel": "Combustible",
  "Store reports": "Reportes de la tienda",
  "Support": "Soporte",
  "TV display": "Pantalla de TV",
  "Tickets": "Solicitudes",
  "Time clock": "Reloj checador",
  "Transactions": "Transacciones",
  "Transfers": "Envíos",
  "Users": "Usuarios",
  "Team": "Equipo",
};

/** A NAV title or label in the current language. */
export function navWord(english: string): string {
  if (getLanguage() === "en") return english;
  return NAV_WORDS_ES[english] ?? english;
}
