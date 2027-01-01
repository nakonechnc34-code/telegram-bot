-- Disposable fixture only, after old employee stage.
ALTER TABLE public.users ADD COLUMN phone text,ADD COLUMN birth_date date,ADD COLUMN hire_date date;
CREATE TABLE public.restaurants(key text PRIMARY KEY,name text NOT NULL,force_status text,territory_manager_id bigint,address text,hours text,phone text,org text,sort integer);
INSERT INTO public.restaurants VALUES
 ('a','Fixture A','open',7,'Street A','10-22','+70000000000','123456',1),
 ('b','Fixture B','open',7,'Street B','10-22',NULL,NULL,2),
 ('c','Fixture C','open',8,'Street C',NULL,NULL,NULL,3),
 ('z','Closed','temporary_closed',7,'Never show',NULL,NULL,NULL,4),
 ('office','Офис','open',7,'Never show office',NULL,NULL,NULL,5);
UPDATE public.users SET restaurant_key='a',additional_restaurant_keys=ARRAY['b','c','z','office'],phone='+70000000001',
 birth_date='1990-01-02',hire_date='2020-03-04' WHERE user_id=1;
INSERT INTO public.users(user_id,login,full_name,position,is_admin,is_super_admin,is_fired,is_blocked,permissions,restaurant_key,additional_restaurant_keys,office_employee,password_hash,phone)
VALUES (2,'EMP02','Fixture Other','Сотрудник',false,false,false,false,'{}','b',ARRAY[]::text[],false,'synthetic-only','+70000000002'),
 (3,'EMP03','Fixture Blocked','Сотрудник',false,false,false,true,'{}','b',ARRAY[]::text[],false,'synthetic-only',NULL),
 (4,'EMP04','Fixture Guest','Тайный гость',false,false,false,false,'{}','b',ARRAY[]::text[],false,'synthetic-only',NULL),
 (5,'EMP05','Fixture Duplicate','Сотрудник',false,false,false,false,'{}','b',ARRAY[]::text[],false,'synthetic-only',NULL),
 (6,'emp05','Fixture Duplicate inactive','Сотрудник',false,false,true,false,'{}','b',ARRAY[]::text[],false,'synthetic-only',NULL);
INSERT INTO central_employee.web_sessions VALUES
 (repeat('a',64),1,now()-interval '1 hour'),
 (repeat('b',64),2,now()-interval '1 hour'),
 (repeat('c',64),2,now()-interval '31 days'),
 (repeat('d',64),3,now()-interval '1 hour'),
 (repeat('e',64),4,now()-interval '1 hour'),
 (repeat('f',64),5,now()-interval '1 hour');
CREATE TABLE public.fixture_session_snapshot AS SELECT * FROM central_employee.web_sessions;
