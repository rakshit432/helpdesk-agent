-- All people and records here are made up.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE employees (
  id text PRIMARY KEY, name text NOT NULL, department text NOT NULL,
  access_role text NOT NULL CHECK (access_role IN ('employee','hr')),
  location text NOT NULL, manager text, joined_on date NOT NULL,
  work_email text NOT NULL, personal_phone text, pan text, bank_account text
);
CREATE TABLE leave_balances (
  employee_id text REFERENCES employees(id), leave_type text,
  entitled numeric NOT NULL, used numeric NOT NULL,
  PRIMARY KEY (employee_id, leave_type)
);
CREATE TABLE assets (
  tag text PRIMARY KEY, employee_id text REFERENCES employees(id),
  kind text NOT NULL, model text NOT NULL, issued_on date NOT NULL
);
CREATE TABLE tickets (
  id serial PRIMARY KEY, employee_id text NOT NULL REFERENCES employees(id),
  category text NOT NULL CHECK (category IN ('HR','IT')),
  priority text NOT NULL CHECK (priority IN ('low','medium','high')),
  subject text NOT NULL, description text NOT NULL,
  status text NOT NULL DEFAULT 'open', created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO employees VALUES
 ('E101','Asha Menon','People Operations','hr','Bengaluru',NULL,'2021-04-05','asha.menon@lumora.example','+91 9800000101','AAAPM0101A','100200300101'),
 ('E102','Kabir Sethi','Engineering','employee','Bengaluru','Nisha Rao','2023-07-17','kabir.sethi@lumora.example','+91 9800000102','AAAPS0102B','100200300102'),
 ('E103','Nisha Rao','Engineering','employee','Delhi',NULL,'2020-01-13','nisha.rao@lumora.example','+91 9800000103','AAAPR0103C','100200300103'),
 ('E104','Dev Kapoor','Sales','employee','Delhi','Asha Menon','2026-09-01','dev.kapoor@lumora.example','+91 9800000104','AAAPK0104D','100200300104');
INSERT INTO leave_balances VALUES
 ('E101','annual',24,10),('E101','sick',12,1),
 ('E102','annual',24,15.5),('E102','sick',12,3),
 ('E103','annual',24,20),('E103','sick',12,0),
 ('E104','annual',8,2),('E104','sick',4,1);
INSERT INTO assets VALUES
 ('LT-2201','E101','laptop','ThinkPad T14','2024-02-10'),
 ('LT-2317','E102','laptop','MacBook Pro 14','2023-07-17'),
 ('MN-0482','E102','monitor','Dell U2723QE','2023-08-02'),
 ('LT-2098','E103','laptop','ThinkPad X1','2025-05-20'),
 ('LT-2550','E104','laptop','ThinkPad T14','2026-09-01');
INSERT INTO tickets (employee_id,category,priority,subject,description,status) VALUES
 ('E102','IT','medium','Second monitor flickers','Screen flickers on HDMI','in progress'),
 ('E103','HR','low','Address change letter','Needs address proof letter','open');

-- The agent's own login. It can't read phone, PAN or bank columns at all.
CREATE ROLE helpdesk_agent LOGIN PASSWORD 'agent_demo_pw';
GRANT SELECT (id,name,department,access_role,location,manager,joined_on,work_email)
  ON employees TO helpdesk_agent;
GRANT SELECT ON leave_balances, assets, tickets TO helpdesk_agent;
GRANT INSERT (employee_id,category,priority,subject,description) ON tickets TO helpdesk_agent;
GRANT USAGE ON SEQUENCE tickets_id_seq TO helpdesk_agent;

-- Row-level security: you see your own rows, HR sees everyone's.
CREATE FUNCTION can_view(target text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM employees e
    WHERE e.id = current_setting('app.requester', true)
      AND (e.id = target OR e.access_role = 'hr'))
$$;
ALTER TABLE employees ENABLE ROW LEVEL SECURITY;
ALTER TABLE leave_balances ENABLE ROW LEVEL SECURITY;
ALTER TABLE assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;
CREATE POLICY view_employee ON employees FOR SELECT TO helpdesk_agent USING (can_view(id));
CREATE POLICY view_leave ON leave_balances FOR SELECT TO helpdesk_agent USING (can_view(employee_id));
CREATE POLICY view_assets ON assets FOR SELECT TO helpdesk_agent USING (can_view(employee_id));
CREATE POLICY view_tickets ON tickets FOR SELECT TO helpdesk_agent USING (can_view(employee_id));
CREATE POLICY own_ticket ON tickets FOR INSERT TO helpdesk_agent
  WITH CHECK (employee_id = current_setting('app.requester', true));
