export type ApiError = {
    code: string;
    message: string;
    details: {
        warnings?: string[];
        can_continue?: boolean;
    };
    request_id: string;
};
export type Role = 'student' | 'leader' | 'counselor';
