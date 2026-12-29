-- ============================================================================
-- SEED DATA FOR TESTING & INITIAL ACADEMY POLICY CONFIGURATION
-- ============================================================================

INSERT INTO academy_policies (policy_key, policy_value, description) VALUES
('monthly_plan', '{"classes_per_cycle": 8, "class_duration_mins": 60}'::jsonb, 'Standard 8-class monthly plan (1 hr per session)'),
('student_compensation', '{"max_compensations_per_cycle": 2, "min_notice_hours": 6, "expiry_weeks": 4}'::jsonb, 'Max 2 student-initiated compensations per 8-class plan; requires >=6h advance notice'),
('vacation_policy', '{"pause_billing_cycle": false, "expiry_weeks_after_return": 4}'::jsonb, 'Plan cycle stays fixed; eligible missed classes become compensations due within 4 weeks after return'),
('travel_buffers', '{"society_gate_buffer_mins": 10, "online_setup_buffer_mins": 5}'::jsonb, 'Default physical gate/elevator buffer and online transition buffer')
ON CONFLICT (policy_key) DO NOTHING;

-- Sample Locations (Including Online + 3 Physical Residential Societies)
INSERT INTO locations (location_id, location_name, location_type, address_line, city, google_place_id, gate_buffer_mins, is_validated) VALUES
('00000000-0000-0000-0000-000000000001', 'Online (Google Meet / Zoom)', 'ONLINE', 'Virtual Classroom', 'Online', NULL, 0, TRUE),
('00000000-0000-0000-0000-000000000002', 'Academy Head Office', 'ACADEMY_OFFICE', 'Main Chess Hub', 'City', 'ChIJ_sample_office_place_id', 5, TRUE),
('00000000-0000-0000-0000-000000000003', 'Prestige Lakeside Society', 'SOCIETY', 'Tower B Clubhouse', 'City', 'ChIJ_sample_society_a', 10, TRUE),
('00000000-0000-0000-0000-000000000004', 'Brigade Gateway Apartments', 'SOCIETY', 'Block 4 Community Room', 'City', 'ChIJ_sample_society_b', 12, TRUE)
ON CONFLICT (location_id) DO NOTHING;

-- Sample Trainers
INSERT INTO trainers (trainer_id, trainer_code, full_name, whatsapp_phone, fide_rating, max_teaching_level, travel_mode, home_location_id) VALUES
('10000000-0000-0000-0000-000000000001', 'TR-001', 'Coach Arjun Mehta', '+919811100001', 1850, 'ADVANCED', 'TWO_WHEELER', '00000000-0000-0000-0000-000000000002'),
('10000000-0000-0000-0000-000000000002', 'TR-002', 'Coach Priya Nair', '+919811100002', 1620, 'INTERMEDIATE', 'TWO_WHEELER', '00000000-0000-0000-0000-000000000002'),
('10000000-0000-0000-0000-000000000003', 'TR-003', 'Coach Vikram Rao', '+919811100003', 2050, 'TOURNAMENT', 'DRIVE', '00000000-0000-0000-0000-000000000002')
ON CONFLICT (trainer_id) DO NOTHING;

-- Sample Parents & Students
INSERT INTO parents (parent_id, full_name, primary_whatsapp) VALUES
('20000000-0000-0000-0000-000000000001', 'Mrs. Kavita Sharma', '+919822200001'),
('20000000-0000-0000-0000-000000000002', 'Mr. Rohan Verma', '+919822200002')
ON CONFLICT (parent_id) DO NOTHING;

INSERT INTO students (student_id, student_code, full_name, age, parent_id, default_location_id, learning_level, preferred_trainer_id) VALUES
('30000000-0000-0000-0000-000000000001', 'STU-001', 'Aarav Sharma', 9, '20000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000003', 'INTERMEDIATE', '10000000-0000-0000-0000-000000000001'),
('30000000-0000-0000-0000-000000000002', 'STU-002', 'Diya Verma', 8, '20000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000004', 'BEGINNER', '10000000-0000-0000-0000-000000000001')
ON CONFLICT (student_id) DO NOTHING;
