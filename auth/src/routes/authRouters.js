import express from "express"
import {
    createUser,
    loginUser,
    refreshTokenController,
    logoutController,
    forgotPassword,
    verifyResetCode,
    resetPassword,
    deleteAccount
} from "../controller/authController.js"
import { authenticate } from "../middleware/authenticate.js"

const router = express.Router()

router.post("/userSignUp", createUser)
router.post("/userLogin", loginUser)
router.post('/refreshToken', refreshTokenController);
router.post('/logout', logoutController);
router.post('/forgotPassword', forgotPassword);
router.post('/verifyResetCode', verifyResetCode);
router.post('/resetPassword', resetPassword);
router.post('/deleteAccount', authenticate, deleteAccount);


export default router