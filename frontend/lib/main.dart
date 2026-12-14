import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:http/http.dart' as http;
import 'dart:convert';

import 'api_client.dart';
import 'search_brain.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();

  if (kIsWeb) {
    SemanticsBinding.instance.ensureSemantics();
  }

  runApp(const MyApp());
}

// COLOR PALETTE 
const Color pageBg = Color(0xFFF7F4F8);
const Color plum = Color(0xFF65466D);
const Color deepPlum = Color(0xFF49364F);
const Color orchid = Color(0xFFE8DCEB);
const Color sage = Color(0xFFE6E8D8);
const Color borderColor = Color(0xFFE8E0E9);
const Color secondaryText = Color(0xFF817486);

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'eHealth Platform',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
          seedColor: plum,
          brightness: Brightness.light,
        ),
        scaffoldBackgroundColor: pageBg,
        appBarTheme: const AppBarTheme(
          backgroundColor: pageBg,
          foregroundColor: deepPlum,
          elevation: 0,
          centerTitle: false,
        ),
        inputDecorationTheme: InputDecorationTheme(
          filled: true,
          fillColor: Colors.white,
          hintStyle: const TextStyle(color: secondaryText),
          labelStyle: const TextStyle(color: secondaryText),
          border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(18),
            borderSide: const BorderSide(color: borderColor),
          ),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(18),
            borderSide: const BorderSide(color: borderColor),
          ),
          focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(18),
            borderSide: const BorderSide(color: plum, width: 1.5),
          ),
        ),
      ),
      home: const AuthScreen(),
    );
  }
}

// =============================================================================
// AUTHENTICATION SCREEN
// =============================================================================
class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key});

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  bool isLoginMode = true;
  bool isStep2Pending = false;
  String? loginSessionToken;
  int? currentQuestionIndex;
  String? currentQuestionText;

  final TextEditingController usernameController = TextEditingController();
  final TextEditingController passwordController = TextEditingController();
  final TextEditingController firstNameController = TextEditingController();
  final TextEditingController lastNameController = TextEditingController();
  final TextEditingController phoneNumberController = TextEditingController();
  String selectedRole = 'patient';

  // Medical background controllers for patient registration
  final TextEditingController ageController = TextEditingController();
  String selectedSex = 'Male';
  final TextEditingController allergiesController = TextEditingController();
  final TextEditingController chronicConditionsController = TextEditingController();
  final TextEditingController currentMedicationsController = TextEditingController();

  final TextEditingController q1Controller =
      TextEditingController(text: "What was your childhood pet's name?");
  final TextEditingController a1Controller = TextEditingController();
  final TextEditingController q2Controller =
      TextEditingController(text: "What is your mother's maiden name?");
  final TextEditingController a2Controller = TextEditingController();
  final TextEditingController q3Controller =
      TextEditingController(text: "What city were you born in?");
  final TextEditingController a3Controller = TextEditingController();

  final TextEditingController securityAnswerController = TextEditingController();

  String statusMessage = '';
  bool isLoading = false;
  final String baseUrl = 'http://localhost:8000';

  @override
  void dispose() {
    usernameController.dispose();
    passwordController.dispose();
    firstNameController.dispose();
    lastNameController.dispose();
    phoneNumberController.dispose();
    ageController.dispose();
    allergiesController.dispose();
    chronicConditionsController.dispose();
    currentMedicationsController.dispose();
    q1Controller.dispose();
    a1Controller.dispose();
    q2Controller.dispose();
    a2Controller.dispose();
    q3Controller.dispose();
    a3Controller.dispose();
    securityAnswerController.dispose();
    super.dispose();
  }

  Future<void> registerUser() async {
    setState(() => isLoading = true);
    final url = Uri.parse('$baseUrl/register');

    final String phone = phoneNumberController.text.trim();

    Map<String, dynamic> bodyData = {
      'username': usernameController.text.trim(),
      'password': passwordController.text.trim(),
      'role': selectedRole,
      'first_name': firstNameController.text.trim(),
      'last_name': lastNameController.text.trim(),
      'phone_number': phone.isEmpty ? null : phone,
      'security_q1': q1Controller.text.trim(),
      'security_a1': a1Controller.text.trim(),
      'security_q2': q2Controller.text.trim(),
      'security_a2': a2Controller.text.trim(),
      'security_q3': q3Controller.text.trim(),
      'security_a3': a3Controller.text.trim(),
    };

    if (selectedRole == 'patient') {
      bodyData['age'] = int.tryParse(ageController.text.trim());
      bodyData['sex'] = selectedSex;
      bodyData['allergies'] = allergiesController.text.trim();
      bodyData['chronic_conditions'] = chronicConditionsController.text.trim();
      bodyData['current_medications'] = currentMedicationsController.text.trim();
    }

    try {
      final response = await http.post(
        url,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(bodyData),
      );

      final data = jsonDecode(response.body);

      setState(() {
        if (response.statusCode == 200) {
          statusMessage = 'Registration successful! Please switch to Login.';
        } else {
          statusMessage = 'Error: ${data['detail'] ?? 'Registration failed'}';
        }
      });
    } catch (e) {
      setState(() {
        statusMessage = 'Backend Connection Error: $e';
      });
    } finally {
      setState(() => isLoading = false);
    }
  }

  Future<void> submitLoginStep1() async {
    setState(() => isLoading = true);
    final url = Uri.parse('$baseUrl/login/step1');

    Map<String, dynamic> bodyData = {
      'username': usernameController.text.trim(),
      'password': passwordController.text.trim(),
    };

    try {
      final response = await http.post(
        url,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(bodyData),
      );

      final data = jsonDecode(response.body);

      setState(() {
        if (response.statusCode == 200) {
          isStep2Pending = true;
          loginSessionToken = data['login_session_token'];
          currentQuestionIndex = data['question_index'];
          currentQuestionText = data['security_question'];
          statusMessage = '';
        } else {
          statusMessage = 'Error: ${data['detail'] ?? 'Login failed'}';
        }
      });
    } catch (e) {
      setState(() {
        statusMessage = 'Connection Error: $e';
      });
    } finally {
      setState(() => isLoading = false);
    }
  }

  Future<void> submitLoginStep2() async {
    setState(() => isLoading = true);
    final url = Uri.parse('$baseUrl/login/step2');

    Map<String, dynamic> bodyData = {
      'login_session_token': loginSessionToken,
      'question_index': currentQuestionIndex,
      'answer': securityAnswerController.text.trim(),
    };

    try {
      final response = await http.post(
        url,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(bodyData),
      );

      final data = jsonDecode(response.body);

      if (response.statusCode == 200) {
        final accessToken = data['access_token'];
        final pseudoId = data['pseudo_id'];

        if (!mounted) return;

        Navigator.of(context).pushReplacement(
          MaterialPageRoute(
            builder: (context) => ChatScreen(
              accessToken: accessToken,
              pseudoId: pseudoId,
              baseUrl: baseUrl,
            ),
          ),
        );
      } else {
        setState(() {
          statusMessage = 'Error: ${data['detail'] ?? 'Invalid security answer'}';
        });
      }
    } catch (e) {
      setState(() {
        statusMessage = 'Connection Error: $e';
      });
    } finally {
      setState(() => isLoading = false);
    }
  }

  void resetFormState() {
    setState(() {
      isLoginMode = !isLoginMode;
      isStep2Pending = false;
      statusMessage = '';
      securityAnswerController.clear();
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Container(
              width: 42,
              height: 42,
              decoration: BoxDecoration(
                color: orchid,
                borderRadius: BorderRadius.circular(14),
              ),
              child: const Icon(Icons.lock_outline_rounded, color: plum, size: 24),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'eHealth Platform',
                    style: TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.w700,
                      color: deepPlum,
                    ),
                  ),
                  Text(
                    isLoginMode ? 'Secure 2FA Login' : 'Account Creation',
                    style: const TextStyle(fontSize: 12, color: secondaryText),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 24.0, vertical: 16.0),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _buildHeaderBanner(),
              const SizedBox(height: 24),

              // LOGIN MODE
              if (isLoginMode) ...[
                if (!isStep2Pending) ...[
                  TextField(
                    controller: usernameController,
                    decoration: const InputDecoration(
                      labelText: 'Username',
                      prefixIcon: Icon(Icons.person_outline, color: plum),
                    ),
                  ),
                  const SizedBox(height: 14),
                  TextField(
                    controller: passwordController,
                    obscureText: true,
                    decoration: const InputDecoration(
                      labelText: 'Password',
                      prefixIcon: Icon(Icons.lock_outline, color: plum),
                    ),
                  ),
                  const SizedBox(height: 20),
                  _buildPrimaryButton(
                    label: 'CONTINUE (STEP 2)',
                    onPressed: isLoading ? null : submitLoginStep1,
                  ),
                ] else ...[
                  // STEP 2: SECURITY QUESTION
                  Container(
                    padding: const EdgeInsets.all(20),
                    decoration: BoxDecoration(
                      color: orchid.withValues(alpha: 0.5),
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: borderColor),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Row(
                          children: [
                            Icon(Icons.security, color: plum, size: 20),
                            SizedBox(width: 8),
                            Text(
                              '2FA Security Verification',
                              style: TextStyle(
                                fontWeight: FontWeight.bold,
                                color: deepPlum,
                                fontSize: 15,
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        Text(
                          currentQuestionText ?? '',
                          style: const TextStyle(
                            fontSize: 16,
                            fontWeight: FontWeight.w600,
                            color: deepPlum,
                            height: 1.3,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 16),
                  TextField(
                    controller: securityAnswerController,
                    decoration: const InputDecoration(
                      labelText: 'Your Answer',
                      prefixIcon: Icon(Icons.verified_user_outlined, color: plum),
                    ),
                  ),
                  const SizedBox(height: 20),
                  _buildPrimaryButton(
                    label: 'VERIFY & LOG IN',
                    onPressed: isLoading ? null : submitLoginStep2,
                  ),
                  const SizedBox(height: 8),
                  TextButton(
                    onPressed: () => setState(() => isStep2Pending = false),
                    child: const Text('← Back to Step 1', style: TextStyle(color: plum)),
                  ),
                ],
              ]
              // REGISTRATION MODE
              else ...[
                TextField(
                  controller: usernameController,
                  decoration: const InputDecoration(labelText: 'Username'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: passwordController,
                  obscureText: true,
                  decoration: const InputDecoration(labelText: 'Password'),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: firstNameController,
                        decoration: const InputDecoration(labelText: 'First Name'),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextField(
                        controller: lastNameController,
                        decoration: const InputDecoration(labelText: 'Last Name'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: phoneNumberController,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(
                    labelText: 'Phone Number',
                    hintText: 'e.g., +14035550105',
                    prefixIcon: Icon(Icons.phone_outlined, color: plum),
                  ),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: selectedRole,
                  decoration: const InputDecoration(labelText: 'User Role'),
                  items: const [
                    DropdownMenuItem(value: 'patient', child: Text('Patient')),
                    DropdownMenuItem(value: 'surgeon', child: Text('Surgeon / Doctor')),
                  ],
                  onChanged: (val) => setState(() => selectedRole = val!),
                ),
                const SizedBox(height: 20),

                // PATIENT MEDICAL BACKGROUND SECTION
                if (selectedRole == 'patient') ...[
                  Container(
                    padding: const EdgeInsets.all(18),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: borderColor),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Patient Health Profile (Optional)',
                          style: TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 15,
                            color: deepPlum,
                          ),
                        ),
                        const SizedBox(height: 4),
                        const Text(
                          'Helps the AI chatbot assess drug interactions and safety warnings accurately.',
                          style: TextStyle(fontSize: 12, color: secondaryText),
                        ),
                        const SizedBox(height: 14),
                        Row(
                          children: [
                            Expanded(
                              child: TextField(
                                controller: ageController,
                                keyboardType: TextInputType.number,
                                decoration: const InputDecoration(labelText: 'Age (Years)'),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: DropdownButtonFormField<String>(
                                initialValue: selectedSex,
                                decoration: const InputDecoration(labelText: 'Sex'),
                                items: const [
                                  DropdownMenuItem(value: 'Male', child: Text('Male')),
                                  DropdownMenuItem(value: 'Female', child: Text('Female')),
                                  DropdownMenuItem(value: 'Other', child: Text('Other')),
                                ],
                                onChanged: (val) => setState(() => selectedSex = val!),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: allergiesController,
                          decoration: const InputDecoration(
                            labelText: 'Known Drug Allergies',
                            hintText: 'e.g., Penicillin, NSAIDs',
                          ),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: chronicConditionsController,
                          decoration: const InputDecoration(
                            labelText: 'Chronic Medical Conditions',
                            hintText: 'e.g., Hypertension, Diabetes, Asthma',
                          ),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: currentMedicationsController,
                          decoration: const InputDecoration(
                            labelText: 'Current Regular Medications',
                            hintText: 'e.g., Aspirin, Metformin',
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 20),
                ],

                // SECURITY QUESTIONS SECTION
                Container(
                  padding: const EdgeInsets.all(18),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(20),
                    border: Border.all(color: borderColor),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Security Questions (Required for 2FA)',
                        style: TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 15,
                          color: deepPlum,
                        ),
                      ),
                      const SizedBox(height: 14),
                      TextField(
                        controller: q1Controller,
                        decoration: const InputDecoration(labelText: 'Question 1'),
                      ),
                      const SizedBox(height: 8),
                      TextField(
                        controller: a1Controller,
                        decoration: const InputDecoration(labelText: 'Answer 1'),
                      ),
                      const SizedBox(height: 14),
                      TextField(
                        controller: q2Controller,
                        decoration: const InputDecoration(labelText: 'Question 2'),
                      ),
                      const SizedBox(height: 8),
                      TextField(
                        controller: a2Controller,
                        decoration: const InputDecoration(labelText: 'Answer 2'),
                      ),
                      const SizedBox(height: 14),
                      TextField(
                        controller: q3Controller,
                        decoration: const InputDecoration(labelText: 'Question 3'),
                      ),
                      const SizedBox(height: 8),
                      TextField(
                        controller: a3Controller,
                        decoration: const InputDecoration(labelText: 'Answer 3'),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 20),
                _buildPrimaryButton(
                  label: 'REGISTER',
                  onPressed: isLoading ? null : registerUser,
                ),
              ],

              const SizedBox(height: 12),
              TextButton(
                onPressed: resetFormState,
                child: Text(
                  isLoginMode
                      ? "Don't have an account? Register here"
                      : 'Already have an account? Log in',
                  style: const TextStyle(
                    color: plum,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),

              if (statusMessage.isNotEmpty) ...[
                const SizedBox(height: 16),
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: statusMessage.contains('Error')
                        ? Colors.red.shade50
                        : sage.withValues(alpha: 0.5),
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(
                      color: statusMessage.contains('Error')
                          ? Colors.red.shade200
                          : borderColor,
                    ),
                  ),
                  child: Text(
                    statusMessage,
                    textAlign: TextAlign.center,
                    style: TextStyle(
                      color: statusMessage.contains('Error')
                          ? Colors.red.shade800
                          : deepPlum,
                      fontWeight: FontWeight.w600,
                      fontSize: 13,
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildHeaderBanner() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFFF0E7F2), Color(0xFFF5F0E9)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            isLoginMode ? 'Welcome back!' : 'Create your account',
            style: const TextStyle(
              fontSize: 22,
              fontWeight: FontWeight.w800,
              color: deepPlum,
              letterSpacing: -0.5,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            isLoginMode
                ? 'Enter your credentials to access the medical assistance platform.'
                : 'Complete registration to interact securely with the platform.',
            style: const TextStyle(
              fontSize: 13,
              height: 1.4,
              color: secondaryText,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPrimaryButton({
    required String label,
    required VoidCallback? onPressed,
  }) {
    return SizedBox(
      height: 52,
      child: FilledButton(
        onPressed: onPressed,
        style: FilledButton.styleFrom(
          backgroundColor: plum,
          foregroundColor: Colors.white,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(18),
          ),
        ),
        child: isLoading
            ? const SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
              )
            : Text(
                label,
                style: const TextStyle(fontSize: 15, fontWeight: FontWeight.bold),
              ),
      ),
    );
  }
}

// =============================================================================
// CHATBOT SCREEN
// =============================================================================
class _Bubble {
  final bool fromUser;
  final String text;
  final List<dynamic> rows;
  List<dynamic> judgedVerdicts;
  bool isValidating;

  _Bubble({
    required this.fromUser,
    required this.text,
    this.rows = const [],
    this.judgedVerdicts = const [],
    this.isValidating = false,
  });
}

class ChatScreen extends StatefulWidget {
  final SearchBrain? brain;
  final String? accessToken;
  final String? pseudoId;
  final String baseUrl;

  const ChatScreen({
    super.key,
    this.brain,
    this.accessToken,
    this.pseudoId,
    required this.baseUrl,
  });

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  late final SearchBrain _brain;
  final TextEditingController _controller = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  final List<_Bubble> _messages = [];
  final List<Map<String, dynamic>> _localHistory = [];

  bool _ready = false;
  bool _loading = false;
  bool _saveHistory = false;
  bool _useProfile = true;
  String _status = 'Connecting to medication information service';

  @override
  void initState() {
    super.initState();

    _brain = widget.brain ??
        SearchBrain(
          ApiClient(),
          accessToken: widget.accessToken,
        );

    _messages.add(
      _Bubble(
        fromUser: false,
        text: 'Welcome! I’m here to help with medication-related '
            'questions. Enter your medication query below to get started.',
      ),
    );

    _connect();
  }

  void _syncBrainPreferences() {
    try {
      (_brain as dynamic).saveHistory = _saveHistory;
    } catch (_) {}
    try {
      (_brain as dynamic).useProfile = _useProfile;
    } catch (_) {}
  }

  void _recordHistoryEntry(String role, String content) {
    if (!_saveHistory || content.trim().isEmpty) return;
    _localHistory.add({'role': role, 'content': content});
  }

  Future<List<Map<String, dynamic>>> _fetchHistoryItems() async {
    try {
      final dynamic raw = await (_brain as dynamic).getHistory();
      if (raw is List) {
        return raw.map<Map<String, dynamic>>((item) {
          if (item is Map) {
            return {
              'role': item['role']?.toString() ?? 'assistant',
              'content': item['content']?.toString() ?? '',
            };
          }
          return {
            'role': 'assistant',
            'content': item?.toString() ?? '',
          };
        }).toList();
      }
    } catch (_) {}
    return _localHistory
        .map<Map<String, dynamic>>((entry) => Map<String, dynamic>.from(entry))
        .toList();
  }

  Future<void> _performClearHistory() async {
    try {
      await (_brain as dynamic).clearHistory();
    } catch (_) {}
    _localHistory.clear();
  }

  Future<void> _connect() async {
    try {
      await _brain.load();
      if (!mounted) return;

      setState(() {
        _ready = true;
        _status = _brain.statusLabel;
      });
    } catch (error) {
      if (!mounted) return;

      setState(() {
        _status = 'Connection unavailable';
        _messages.add(
          _Bubble(
            fromUser: false,
            text: 'I could not connect to the medication information '
                'service. Please check the API connection and try again.\n\n'
                'Details: $error',
          ),
        );
      });
    }
    _scrollToBottom();
  }

  Future<void> _send() async {
    final query = _controller.text.trim();
    if (query.isEmpty || _loading) return;

    setState(() {
      _messages.add(_Bubble(fromUser: true, text: query));
      _recordHistoryEntry('user', query);
      _controller.clear();
      _loading = true;
    });

    _scrollToBottom();

    try {
      final response = await http.post(
        Uri.parse('${widget.baseUrl}/chat'),
        headers: {
          'Content-Type': 'application/json',
          if (widget.accessToken != null) 'Authorization': 'Bearer ${widget.accessToken}',
        },
        body: jsonEncode({
          'message': query,
          'use_profile': _useProfile,
          'save_history': _saveHistory,
        }),
      );

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body);
        final replyText = data['reply']?.toString() ?? '';
        if (!mounted) return;

        setState(() {
          _messages.add(
            _Bubble(
              fromUser: false,
              text: replyText,
              judgedVerdicts: data['judged_verdicts'] ?? [],
            ),
          );
          _recordHistoryEntry('assistant', replyText);
        });
      } else {
        if (!mounted) return;
        setState(() {
          _messages.add(
            _Bubble(
              fromUser: false,
              text: 'Service error (${response.statusCode}): ${response.body}',
            ),
          );
        });
      }
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _messages.add(
          _Bubble(
            fromUser: false,
            text: 'I could not process your medication query. Details: $error',
          ),
        );
      });
    } finally {
      if (mounted) {
        setState(() => _loading = false);
        _scrollToBottom();
      }
    }
  }

  Future<void> _validateMessage(_Bubble message) async {
    setState(() {
      message.isValidating = true;
    });

    try {
      final url = Uri.parse('${widget.baseUrl}/validate');
      final response = await http.post(
        url,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'sample': message.text}),
      );

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body);
        if (!mounted) return;
        setState(() {
          message.judgedVerdicts = data['judged_verdicts'] ?? [];
        });
      }
    } catch (e) {
      // if connection error to validator occurs
    } finally {
      if (mounted) {
        setState(() {
          message.isValidating = false;
        });
      }
    }
  }

  // ===========================================================================
  // CHAT HISTORY
  // ===========================================================================

  Future<void> _showChatHistory() async {
    try {
      final history = await _fetchHistoryItems();

      if (!mounted) return;

      await showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        backgroundColor: pageBg,
        builder: (sheetContext) {
          return SafeArea(
            child: SizedBox(
              height: MediaQuery.of(sheetContext).size.height * 0.75,
              child: Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.all(18),
                    child: Row(
                      children: [
                        const Expanded(
                          child: Text(
                            'Chat History',
                            style: TextStyle(
                              fontSize: 20,
                              fontWeight: FontWeight.bold,
                              color: deepPlum,
                            ),
                          ),
                        ),
                        IconButton(
                          tooltip: 'Clear history',
                          icon: const Icon(
                            Icons.delete_outline_rounded,
                            color: Colors.redAccent,
                          ),
                          onPressed: _confirmClearHistory,
                        ),
                        IconButton(
                          icon: const Icon(
                            Icons.close,
                            color: deepPlum,
                          ),
                          onPressed: () => Navigator.pop(sheetContext),
                        ),
                      ],
                    ),
                  ),
                  const Divider(color: borderColor),
                  Expanded(
                    child: history.isEmpty
                        ? const Center(
                            child: Text(
                              'No saved chat history yet.',
                              style: TextStyle(color: secondaryText),
                            ),
                          )
                        : ListView.builder(
                            padding: const EdgeInsets.all(16),
                            itemCount: history.length,
                            itemBuilder: (context, index) {
                              final item = history[index];
                              final isUser = item['role'] == 'user';

                              return ListTile(
                                leading: Icon(
                                  isUser
                                      ? Icons.person_outline
                                      : Icons.medical_services_outlined,
                                  color: plum,
                                ),
                                title: Text(
                                  isUser ? 'You' : 'Medication Assistant',
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w600,
                                    color: deepPlum,
                                  ),
                                ),
                                subtitle: Text(
                                  item['content']?.toString() ?? '',
                                  maxLines: 3,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              );
                            },
                          ),
                  ),
                  if (history.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.all(16),
                      child: SizedBox(
                        width: double.infinity,
                        child: FilledButton.icon(
                          style: FilledButton.styleFrom(
                            backgroundColor: plum,
                            foregroundColor: Colors.white,
                          ),
                          icon: const Icon(Icons.restore_rounded),
                          label: const Text('Load history into chat'),
                          onPressed: () {
                            setState(() {
                              _messages
                                ..clear()
                                ..addAll(
                                  history.map(
                                    (item) => _Bubble(
                                      fromUser: item['role'] == 'user',
                                      text: item['content']?.toString() ?? '',
                                    ),
                                  ),
                                );
                            });

                            Navigator.pop(sheetContext);
                            _scrollToBottom();
                          },
                        ),
                      ),
                    ),
                ],
              ),
            ),
          );
        },
      );
    } catch (error) {
      if (!mounted) return;

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Could not load chat history: $error'),
        ),
      );
    }
  }

  Future<void> _confirmClearHistory() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) {
        return AlertDialog(
          title: const Text('Clear chat history?'),
          content: const Text(
            'This will permanently delete your saved conversations. '
            'This action cannot be undone.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('Cancel'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text(
                'Clear history',
                style: TextStyle(color: Colors.red),
              ),
            ),
          ],
        );
      },
    );

    if (confirmed != true) return;

    try {
      await _performClearHistory();

      if (!mounted) return;

      Navigator.of(context).pop();

      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Saved chat history cleared.'),
        ),
      );
    } catch (error) {
      if (!mounted) return;

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Could not clear history: $error'),
        ),
      );
    }
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 250),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  void dispose() {
    _controller.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Container(
              width: 42,
              height: 42,
              decoration: BoxDecoration(
                color: orchid,
                borderRadius: BorderRadius.circular(14),
              ),
              child: const Icon(Icons.medication_outlined, color: plum, size: 25),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Medication Query ChatBot',
                    style: TextStyle(
                      fontSize: 17,
                      fontWeight: FontWeight.w700,
                      color: deepPlum,
                    ),
                  ),
                  if (widget.pseudoId != null)
                    Text(
                      'ID: ${widget.pseudoId}',
                      style: const TextStyle(fontSize: 11, color: secondaryText),
                    ),
                ],
              ),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Chat history',
            icon: const Icon(
              Icons.history_rounded,
              color: plum,
            ),
            onPressed: _showChatHistory,
          ),
          IconButton(
            icon: const Icon(Icons.logout_rounded, color: plum),
            tooltip: 'Log out / Return to Login',
            onPressed: () {
              Navigator.of(context).pushReplacement(
                MaterialPageRoute(builder: (context) => const AuthScreen()),
              );
            },
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            Expanded(
              child: ListView(
                controller: _scrollController,
                padding: const EdgeInsets.fromLTRB(20, 12, 20, 20),
                children: [
                  _buildWelcomePanel(),
                  const SizedBox(height: 18),
                  Row(
                    children: [
                      Container(
                        width: 8,
                        height: 8,
                        decoration: BoxDecoration(
                          color: _ready ? Colors.green : Colors.orange,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _status,
                          style: const TextStyle(fontSize: 12, color: secondaryText),
                        ),
                      ),
                      FilterChip(
                        selected: _useProfile,
                        selectedColor: orchid,
                        checkmarkColor: plum,
                        label: Text(
                          _useProfile ? 'Profile: ON' : 'Profile: OFF',
                          style: TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w600,
                            color: _useProfile ? deepPlum : secondaryText,
                          ),
                        ),
                        onSelected: (val) {
                          setState(() {
                            _useProfile = val;
                            _syncBrainPreferences();
                          });
                        },
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),

                  /// PRIVACY AND DATA SHARING SETTINGS
                  Container(
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: borderColor),
                    ),
                    child: Material(
                      color: Colors.transparent,
                      borderRadius: BorderRadius.circular(18),
                      clipBehavior: Clip.antiAlias,
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 8,
                        ),
                        child: Column(
                          children: [
                            SwitchListTile(
                              contentPadding: EdgeInsets.zero,
                              activeThumbColor: plum,
                              title: const Text(
                                'Save chat history',
                                style: TextStyle(
                                  fontSize: 14,
                                  fontWeight: FontWeight.w600,
                                  color: deepPlum,
                                ),
                              ),
                              subtitle: const Text(
                                'Save conversations and use them for follow-up context.',
                                style: TextStyle(
                                  fontSize: 12,
                                  color: secondaryText,
                                ),
                              ),
                              value: _saveHistory,
                              onChanged: (value) {
                                setState(() {
                                  _saveHistory = value;
                                  _syncBrainPreferences();
                                });
                              },
                            ),
                            const Divider(
                              height: 1,
                              color: borderColor,
                            ),
                            SwitchListTile(
                              contentPadding: EdgeInsets.zero,
                              activeThumbColor: plum,
                              title: const Text(
                                'Share medical profile',
                                style: TextStyle(
                                  fontSize: 14,
                                  fontWeight: FontWeight.w600,
                                  color: deepPlum,
                                ),
                              ),
                              subtitle: const Text(
                                'Allow the chatbot to retrieve your patient profile for medication-related answers.',
                                style: TextStyle(
                                  fontSize: 12,
                                  color: secondaryText,
                                ),
                              ),
                              value: _useProfile,
                              onChanged: (value) {
                                setState(() {
                                  _useProfile = value;
                                  _syncBrainPreferences();
                                });
                              },
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),

                  const SizedBox(height: 22),
                  ..._messages.map((m) => _MessageTile(
                        message: m,
                        onValidate: () => _validateMessage(m),
                      )),
                  if (_loading)
                    const Padding(
                      padding: EdgeInsets.only(top: 12, bottom: 16),
                      child: Row(
                        children: [
                          SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2, color: plum),
                          ),
                          SizedBox(width: 10),
                          Text(
                            'Processing your query...',
                            style: TextStyle(color: secondaryText, fontSize: 13),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
            _buildComposer(),
          ],
        ),
      ),
    );
  }

  Widget _buildWelcomePanel() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(22),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFFF0E7F2), Color(0xFFF5F0E9)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.all(11),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.8),
              borderRadius: BorderRadius.circular(15),
            ),
            child: const Icon(Icons.health_and_safety_outlined, color: plum, size: 26),
          ),
          const SizedBox(height: 18),
          const Text(
            'How can I help you today?',
            style: TextStyle(
              fontSize: 23,
              fontWeight: FontWeight.w800,
              color: deepPlum,
            ),
          ),
          const SizedBox(height: 8),
          const Text(
            'Enter a medication name or ask a medication-related question to get started.',
            style: TextStyle(fontSize: 14, height: 1.5, color: secondaryText),
          ),
        ],
      ),
    );
  }

  Widget _buildComposer() {
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
      decoration: const BoxDecoration(
        color: pageBg,
        border: Border(top: BorderSide(color: borderColor)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(
            child: TextField(
              controller: _controller,
              minLines: 1,
              maxLines: 5,
              onSubmitted: (_) => _send(),
              decoration: const InputDecoration(
                hintText: 'Enter your medication query...',
                contentPadding: EdgeInsets.symmetric(horizontal: 17, vertical: 14),
              ),
            ),
          ),
          const SizedBox(width: 10),
          SizedBox(
            height: 52,
            width: 52,
            child: FilledButton(
              onPressed: _loading ? null : _send,
              style: FilledButton.styleFrom(
                backgroundColor: plum,
                foregroundColor: Colors.white,
                padding: EdgeInsets.zero,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(17),
                ),
              ),
              child: const Icon(Icons.arrow_upward_rounded),
            ),
          ),
        ],
      ),
    );
  }
}

class _MessageTile extends StatelessWidget {
  final _Bubble message;
  final VoidCallback onValidate;

  const _MessageTile({required this.message, required this.onValidate});

  Color _getColorForVerdict(String status) {
    String upper = status.toUpperCase();
    if (upper.contains('CORRECT') && !upper.contains('IN')) {
      return Colors.green.shade100;
    } else if (upper.contains('NOT') || upper.contains('UNVERIFIED')) {
      return Colors.yellow.shade200;
    } else {
      return Colors.red.shade100;
    }
  }

  Widget _buildValidatedContent() {
    if (message.judgedVerdicts.isEmpty) {
      return SelectableText(
        message.text,
        style: const TextStyle(fontSize: 14, height: 1.6, color: deepPlum),
      );
    }

    List<InlineSpan> textSpans = [];
    Set<String> renderedSentences = {};
    for (var item in message.judgedVerdicts) {
      String sentence = '';
      String status = 'UNKNOWN';

      if (item is Map) {
        if (item.containsKey('claim') && item['claim'] is Map) {
          sentence = item['claim']['sentence']?.toString() ?? '';
        } else {
          sentence = item['sentence']?.toString() ?? item['claim']?.toString() ?? '';
        }

        status = item['status']?.toString() ?? item['verdict']?.toString() ?? 'UNKNOWN';
      } else {
        sentence = item.toString();
      }

      if (sentence.isEmpty || renderedSentences.contains(sentence)) continue;
      renderedSentences.add(sentence);

      Color bgCol = _getColorForVerdict(status);

      textSpans.add(
        WidgetSpan(
          child: Container(
            color: bgCol,
            padding: const EdgeInsets.symmetric(horizontal: 3, vertical: 2),
            margin: const EdgeInsets.only(bottom: 2, right: 2),
            child: Text(
              "$sentence ",
              style: const TextStyle(fontSize: 14, height: 1.6, color: deepPlum),
            ),
          ),
        ),
      );
    }

    return RichText(
      text: TextSpan(children: textSpans),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isUser = message.fromUser;

    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.88,
        ),
        margin: const EdgeInsets.only(bottom: 14),
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
          color: isUser ? orchid : Colors.white,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(19),
            topRight: const Radius.circular(19),
            bottomLeft: Radius.circular(isUser ? 19 : 5),
            bottomRight: Radius.circular(isUser ? 5 : 19),
          ),
          border: Border.all(
            color: isUser ? const Color(0xFFDFD0E4) : borderColor,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  isUser ? Icons.person_outline_rounded : Icons.medical_services_outlined,
                  size: 16,
                  color: plum,
                ),
                const SizedBox(width: 7),
                Text(
                  isUser ? 'You' : 'Medication Assistant',
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: plum,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 9),
            _buildValidatedContent(),
            if (!isUser) ...[
              const SizedBox(height: 12),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  message.isValidating
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2, color: plum),
                        )
                      : TextButton.icon(
                          onPressed: onValidate,
                          icon: const Icon(Icons.verified_outlined, size: 16, color: plum),
                          label: Text(
                            message.judgedVerdicts.isEmpty ? 'Validate Response' : 'Re-validate',
                            style: const TextStyle(fontSize: 12, color: plum, fontWeight: FontWeight.bold),
                          ),
                        ),
                ],
              ),
            ],
            if (message.rows.isNotEmpty) ...[
              const SizedBox(height: 12),
              ...message.rows.take(6).map((row) => _RowCard(row: row)),
            ],
          ],
        ),
      ),
    );
  }
}

class _RowCard extends StatelessWidget {
  final dynamic row;

  const _RowCard({required this.row});

  @override
  Widget build(BuildContext context) {
    final entries = row is Map ? row.entries.toList() : <dynamic>[];
    if (entries.isEmpty) return const SizedBox.shrink();

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: sage.withValues(alpha: 0.55),
        borderRadius: BorderRadius.circular(13),
        border: Border.all(color: borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: entries.map<Widget>((entry) {
          return Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Text.rich(
              TextSpan(
                children: [
                  TextSpan(
                    text: '${entry.key}: ',
                    style: const TextStyle(fontWeight: FontWeight.w700, color: deepPlum),
                  ),
                  TextSpan(text: '${entry.value}', style: const TextStyle(color: deepPlum)),
                ],
              ),
              style: const TextStyle(fontSize: 12, height: 1.4),
            ),
          );
        }).toList(),
      ),
    );
  }
}